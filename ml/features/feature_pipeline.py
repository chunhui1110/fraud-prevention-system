"""
特徵工程 Pipeline
定期從 PostgreSQL 計算並更新 user_features 表
"""
import asyncpg
import redis.asyncio as redis
import asyncio
import json
import os
import logging
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://fraud:fraud@localhost:5432/fraud_db")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")


class FeaturePipeline:
    def __init__(self):
        self.pg_pool = None
        self.redis_client = None

    async def connect(self):
        self.pg_pool = await asyncpg.create_pool(DATABASE_URL)
        self.redis_client = redis.from_url(REDIS_URL, decode_responses=True)

    async def compute_user_features(self, user_id: str) -> dict:
        """計算單一用戶的所有特徵"""
        async with self.pg_pool.acquire() as conn:
            now = datetime.utcnow()

            # 交易特徵
            tx_stats = await conn.fetchrow("""
                SELECT
                    COUNT(*) FILTER (WHERE event_time > $2 - INTERVAL '1 hour') AS tx_count_1h,
                    COUNT(*) FILTER (WHERE event_time > $2 - INTERVAL '24 hours') AS tx_count_24h,
                    SUM((payload->>'amount')::float) FILTER (WHERE event_time > $2 - INTERVAL '24 hours') AS tx_amount_24h,
                    AVG((payload->>'amount')::float) FILTER (WHERE event_time > $2 - INTERVAL '30 days') AS tx_amount_avg_30d,
                    STDDEV((payload->>'amount')::float) FILTER (WHERE event_time > $2 - INTERVAL '30 days') AS tx_amount_std_30d
                FROM events
                WHERE user_id = $1 AND event_type = 'transaction'
            """, user_id, now)

            # 退款特徵
            refund_stats = await conn.fetchrow("""
                SELECT
                    COUNT(*) FILTER (WHERE event_time > $2 - INTERVAL '7 days') AS refund_count_7d,
                    COUNT(*)::float / NULLIF(
                        (SELECT COUNT(*) FROM events WHERE user_id = $1 AND event_type = 'transaction'
                         AND event_time > $2 - INTERVAL '30 days'), 0
                    ) AS refund_rate_30d
                FROM events
                WHERE user_id = $1 AND event_type = 'refund'
                AND event_time > $2 - INTERVAL '30 days'
            """, user_id, now)

            # 登入行為特徵
            login_stats = await conn.fetchrow("""
                SELECT
                    COUNT(DISTINCT ip_address) FILTER (WHERE event_time > $2 - INTERVAL '7 days') AS distinct_ips_7d,
                    COUNT(DISTINCT device_id) FILTER (WHERE event_time > $2 - INTERVAL '7 days') AS distinct_devices_7d
                FROM events
                WHERE user_id = $1
            """, user_id, now)

            # 風險歷史
            risk_stats = await conn.fetchrow("""
                SELECT COUNT(*) AS fraud_flag_count,
                       MAX(risk_score) AS last_risk_score
                FROM risk_decisions
                WHERE user_id = $1 AND decision = 'block'
            """, user_id)

            features = {
                "user_id": user_id,
                "updated_at": now.isoformat(),
                "tx_count_1h": int(tx_stats["tx_count_1h"] or 0),
                "tx_count_24h": int(tx_stats["tx_count_24h"] or 0),
                "tx_amount_24h": float(tx_stats["tx_amount_24h"] or 0),
                "tx_amount_avg_30d": float(tx_stats["tx_amount_avg_30d"] or 0),
                "tx_amount_std_30d": float(tx_stats["tx_amount_std_30d"] or 0),
                "refund_count_7d": int(refund_stats["refund_count_7d"] or 0),
                "refund_rate_30d": float(refund_stats["refund_rate_30d"] or 0),
                "distinct_ips_7d": int(login_stats["distinct_ips_7d"] or 0),
                "distinct_devices_7d": int(login_stats["distinct_devices_7d"] or 0),
                "fraud_flag_count": int(risk_stats["fraud_flag_count"] or 0),
                "last_risk_score": float(risk_stats["last_risk_score"] or 0),
            }

            # 更新資料庫
            await conn.execute("""
                INSERT INTO user_features (user_id, updated_at, tx_count_1h, tx_count_24h,
                    tx_amount_24h, tx_amount_avg_30d, tx_amount_std_30d,
                    refund_count_7d, refund_rate_30d, distinct_ips_7d,
                    distinct_devices_7d, fraud_flag_count, last_risk_score)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
                ON CONFLICT (user_id) DO UPDATE SET
                    updated_at = EXCLUDED.updated_at,
                    tx_count_1h = EXCLUDED.tx_count_1h,
                    tx_count_24h = EXCLUDED.tx_count_24h,
                    tx_amount_24h = EXCLUDED.tx_amount_24h,
                    tx_amount_avg_30d = EXCLUDED.tx_amount_avg_30d,
                    tx_amount_std_30d = EXCLUDED.tx_amount_std_30d,
                    refund_count_7d = EXCLUDED.refund_count_7d,
                    refund_rate_30d = EXCLUDED.refund_rate_30d,
                    distinct_ips_7d = EXCLUDED.distinct_ips_7d,
                    distinct_devices_7d = EXCLUDED.distinct_devices_7d,
                    fraud_flag_count = EXCLUDED.fraud_flag_count,
                    last_risk_score = EXCLUDED.last_risk_score
            """, user_id, now,
                features["tx_count_1h"], features["tx_count_24h"],
                features["tx_amount_24h"], features["tx_amount_avg_30d"],
                features["tx_amount_std_30d"], features["refund_count_7d"],
                features["refund_rate_30d"], features["distinct_ips_7d"],
                features["distinct_devices_7d"], features["fraud_flag_count"],
                features["last_risk_score"]
            )

            # 更新 Redis 快取
            await self.redis_client.setex(
                f"features:{user_id}", 3600, json.dumps(features)
            )

            return features

    async def run_batch_update(self):
        """批次更新所有活躍用戶特徵（每小時執行）"""
        async with self.pg_pool.acquire() as conn:
            active_users = await conn.fetch("""
                SELECT DISTINCT user_id FROM events
                WHERE event_time > NOW() - INTERVAL '24 hours'
            """)

        logger.info(f"批次更新 {len(active_users)} 位活躍用戶特徵")
        tasks = [self.compute_user_features(row["user_id"]) for row in active_users]
        await asyncio.gather(*tasks, return_exceptions=True)
        logger.info("✅ 批次特徵更新完成")


async def main():
    pipeline = FeaturePipeline()
    await pipeline.connect()
    await pipeline.run_batch_update()


if __name__ == "__main__":
    asyncio.run(main())
