"""
Kafka 事件發布模組
"""
from aiokafka import AIOKafkaProducer
import json
import os
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")


class KafkaEventProducer:
    def __init__(self):
        self.producer: AIOKafkaProducer = None
        self._healthy = False

    async def initialize(self):
        try:
            self.producer = AIOKafkaProducer(
                bootstrap_servers=KAFKA_BOOTSTRAP,
                value_serializer=lambda v: json.dumps(v, default=str).encode()
            )
            await self.producer.start()
            self._healthy = True
            logger.info("✅ Kafka Producer 連線成功")
        except Exception as e:
            logger.warning(f"Kafka 連線失敗（非致命）: {e}")

    async def publish(self, topic: str, payload: dict):
        if not self.producer or not self._healthy:
            return
        try:
            payload["published_at"] = datetime.utcnow().isoformat()
            await self.producer.send_and_wait(topic, payload)
        except Exception as e:
            logger.error(f"Kafka 發布失敗: {e}")

    async def close(self):
        if self.producer:
            await self.producer.stop()

    def status(self) -> str:
        return "healthy" if self._healthy else "unavailable"
