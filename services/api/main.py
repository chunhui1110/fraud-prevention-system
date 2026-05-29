"""
智慧防詐系統 - 主要 API 服務
FastAPI application for fraud detection decision orchestration
"""
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import uvicorn
import uuid
import time
import logging

from models import FraudEvent, DecisionResponse, HealthResponse
from orchestrator import DecisionOrchestrator
from kafka_producer import KafkaEventProducer
from metrics import setup_metrics, record_decision

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

orchestrator = DecisionOrchestrator()
kafka_producer = KafkaEventProducer()


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("🚀 啟動防詐系統 API...")
    await orchestrator.initialize()
    await kafka_producer.initialize()
    yield
    logger.info("🛑 關閉防詐系統 API...")
    await kafka_producer.close()


app = FastAPI(
    title="智慧防詐系統 API",
    description="即時詐騙偵測與風險決策系統",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

setup_metrics(app)


@app.get("/health", response_model=HealthResponse)
async def health_check():
    return HealthResponse(
        status="healthy",
        version="1.0.0",
        components={
            "rule_engine": orchestrator.rule_engine_status(),
            "ml_inference": orchestrator.ml_inference_status(),
            "kafka": kafka_producer.status(),
        }
    )


@app.post("/v1/events/evaluate", response_model=DecisionResponse)
async def evaluate_event(event: FraudEvent, background_tasks: BackgroundTasks):
    """
    接收業務事件，回傳即時風險決策
    目標延遲: P99 < 100ms
    """
    start_time = time.time()
    decision_id = str(uuid.uuid4())

    try:
        decision = await orchestrator.evaluate(event, decision_id)
        latency_ms = (time.time() - start_time) * 1000

        # 非同步寫入 Kafka，不阻塞回應
        background_tasks.add_task(
            kafka_producer.publish,
            topic="fraud-decisions-output",
            payload={**decision.dict(), "latency_ms": latency_ms}
        )

        record_decision(decision.decision, event.event_type, latency_ms)
        logger.info(f"[{decision_id}] {event.event_type} → {decision.decision} ({latency_ms:.1f}ms)")

        return decision

    except Exception as e:
        logger.error(f"[{decision_id}] 決策失敗: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/v1/feedback")
async def submit_feedback(decision_id: str, is_fraud: bool, reviewed_by: str):
    """
    審核員反饋接口，用於模型持續優化
    """
    await orchestrator.record_feedback(decision_id, is_fraud, reviewed_by)
    return {"status": "accepted", "decision_id": decision_id}


@app.get("/v1/rules")
async def list_rules():
    """列出所有啟用中的規則"""
    return orchestrator.rule_engine.list_rules()


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
