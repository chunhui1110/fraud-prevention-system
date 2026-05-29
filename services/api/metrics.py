"""
Prometheus 指標收集
"""
from prometheus_client import Counter, Histogram, make_asgi_app
from fastapi import FastAPI
import time

# 定義指標
DECISIONS_TOTAL = Counter(
    "fraud_decisions_total",
    "決策總數",
    ["decision", "event_type"]
)

DECISION_LATENCY = Histogram(
    "fraud_decision_duration_seconds",
    "決策延遲（秒）",
    buckets=[0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0]
)

RISK_SCORE = Histogram(
    "fraud_risk_score",
    "風險分數分佈",
    buckets=[0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
)


def setup_metrics(app: FastAPI):
    metrics_app = make_asgi_app()
    app.mount("/metrics", metrics_app)


def record_decision(decision: str, event_type: str, latency_ms: float):
    DECISIONS_TOTAL.labels(decision=decision, event_type=event_type).inc()
    DECISION_LATENCY.observe(latency_ms / 1000)
