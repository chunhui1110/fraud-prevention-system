"""
規則引擎服務
支援動態熱更新規則，無需重新部署
"""
from fastapi import FastAPI
import uvicorn
import logging
from rule_engine import RuleEngine
from models import RuleEvaluationRequest, RuleEvaluationResponse

logger = logging.getLogger(__name__)
app = FastAPI(title="規則引擎服務", version="1.0.0")
engine = RuleEngine()


@app.on_event("startup")
async def startup():
    await engine.load_rules()
    logger.info(f"✅ 規則引擎啟動，載入 {len(engine.rules)} 條規則")


@app.post("/evaluate", response_model=RuleEvaluationResponse)
async def evaluate(request: RuleEvaluationRequest):
    return engine.evaluate(request.event, request.features)


@app.post("/rules/reload")
async def reload_rules():
    """熱更新規則，不需重啟服務"""
    await engine.load_rules()
    return {"status": "reloaded", "rule_count": len(engine.rules)}


@app.get("/rules")
def list_rules():
    return engine.list_rules()


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8001, reload=True)
