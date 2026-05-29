"""
特徵存儲 - Redis 快取 + PostgreSQL 持久化
"""
import redis.asyncio as redis
import asyncpg
import json
import os
import logging
from models import UserFeatures

logger = logging.getLogger(__name__)

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://fraud:fraud@localhost:5432/fraud_db")
FEATURE_TTL = 3600  # 特徵快取 1 小時


class FeatureStore:
    def __init__(self):
        self.redis: redis.Redis = None
        self.pg_pool: asyncpg.Pool = None

    async def connect(self):
        self.redis = redis.from_url(REDIS_URL, decode_responses=True)
        self.pg_pool = await asyncpg.create_pool(DATABASE_URL, min_size=2, max_size=10)
        logger.info("✅ FeatureStore 連線成功")

    async def get_features(self, user_id: str) -> UserFeatures:
        # 優先從 Redis 讀取
        cache_key = f"features:{user_id}"
        cached = await self.redis.get(cache_key)

        if cached:
            return UserFeatures(**json.loads(cached))

        # Cache miss：從 PostgreSQL 讀取並寫入快取
        features = await self._load_from_db(user_id)
        await self.redis.setex(cache_key, FEATURE_TTL, features.json())
        return features

    async def _load_from_db(self, user_id: str) -> UserFeatures:
        async with self.pg_pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT * FROM user_features WHERE user_id = $1", user_id
            )
            if row:
                return UserFeatures(**dict(row))
            # 新用戶，回傳預設特徵
            return UserFeatures(user_id=user_id)

    async def save_feedback(self, decision_id: str, is_fraud: bool, reviewed_by: str):
        async with self.pg_pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE risk_decisions
                SET review_result = $1, reviewed_by = $2, review_at = NOW()
                WHERE decision_id = $3
                """,
                "confirmed_fraud" if is_fraud else "false_positive",
                reviewed_by,
                decision_id
            )
