"""
ML 推論服務
XGBoost + Isolation Forest 雙模型推論
"""
from fastapi import FastAPI
import uvicorn
import logging
from predictor import FraudPredictor

logger = logging.getLogger(__name__)
app = FastAPI(title="ML 推論服務", version="1.0.0")
predictor = FraudPredictor()


@app.on_event("startup")
async def startup():
    predictor.load_models()
    logger.info("✅ ML 推論服務啟動")


@app.post("/predict")
async def predict(request: dict):
    features = request.get("features", {})
    return predictor.predict(features)


@app.get("/model/info")
def model_info():
    return predictor.model_info()


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8002, reload=True)
