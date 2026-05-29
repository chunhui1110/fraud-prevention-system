"""
Canary 部署監控腳本
持續觀察關鍵指標，若超標則自動回滾
"""
import requests
import time
import sys
import argparse
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

PROMETHEUS_URL = "http://prometheus:9090"


def query_prometheus(promql: str) -> float:
    resp = requests.get(f"{PROMETHEUS_URL}/api/v1/query", params={"query": promql})
    data = resp.json()
    if data["status"] == "success" and data["data"]["result"]:
        return float(data["data"]["result"][0]["value"][1])
    return 0.0


def check_canary_health(max_error_rate: float, max_p99_latency_ms: float) -> tuple[bool, str]:
    # 錯誤率
    error_rate = query_prometheus(
        'rate(http_requests_total{status=~"5.."}[5m]) / rate(http_requests_total[5m])'
    )
    if error_rate > max_error_rate:
        return False, f"錯誤率 {error_rate:.2%} 超過門檻 {max_error_rate:.2%}"

    # P99 延遲
    p99_ms = query_prometheus(
        'histogram_quantile(0.99, rate(fraud_decision_duration_seconds_bucket[5m])) * 1000'
    )
    if p99_ms > max_p99_latency_ms:
        return False, f"P99 延遲 {p99_ms:.0f}ms 超過門檻 {max_p99_latency_ms:.0f}ms"

    return True, f"✅ 正常（錯誤率: {error_rate:.3%}, P99: {p99_ms:.0f}ms）"


def monitor(duration: int, max_error_rate: float, max_p99_latency: float):
    logger.info(f"開始監控 Canary，持續 {duration} 秒...")
    end_time = time.time() + duration
    check_interval = 30

    while time.time() < end_time:
        healthy, message = check_canary_health(max_error_rate, max_p99_latency)
        logger.info(f"Canary 狀態: {message}")

        if not healthy:
            logger.error(f"❌ Canary 不健康，觸發回滾: {message}")
            sys.exit(1)

        remaining = int(end_time - time.time())
        logger.info(f"剩餘監控時間: {remaining}s")
        time.sleep(check_interval)

    logger.info("✅ Canary 監控通過，準備全量部署")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--duration", type=int, default=900)
    parser.add_argument("--max-error-rate", type=float, default=0.01)
    parser.add_argument("--max-p99-latency", type=float, default=100)
    args = parser.parse_args()

    monitor(args.duration, args.max_error_rate, args.max_p99_latency)
