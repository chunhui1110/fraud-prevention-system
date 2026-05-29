"""
決策協調模組
整合規則引擎 + ML 推論，輸出最終決策
"""
import httpx
import asyncio
import logging
from datetime import datetime
from models import FraudEvent, DecisionResponse, Decision, UserFeatures
from feature_store import FeatureStore

logger = logging.getLogger(__name__)

RULE_ENGINE_URL = "http://rule-engine:8001"
ML_INFERENCE_URL = "http://ml-inference:8002"


class DecisionOrchestrator:
    def __init__(self):
        self.feature_store = FeatureStore()
        self.http_client: httpx.AsyncClient = None
        self._rule_engine_healthy = False
        self._ml_healthy = False

    async def initialize(self):
        self.http_client = httpx.AsyncClient(timeout=0.05)  # 50ms 超時
        await self.feature_store.connect()

    async def evaluate(self, event: FraudEvent, decision_id: str) -> DecisionResponse:
        # Step 1: 取得用戶特徵（Redis 快取，< 5ms）
        features = await self.feature_store.get_features(event.user_id)
        enriched_features = self._enrich_features(features, event)

        # Step 2: 並行執行規則引擎 + ML 推論
        rule_task = self._call_rule_engine(event, enriched_features)
        ml_task = self._call_ml_inference(enriched_features)

        rule_result, ml_result = await asyncio.gather(
            rule_task, ml_task, return_exceptions=True
        )

        # Step 3: 決策協調
        return self._make_decision(
            decision_id, event, rule_result, ml_result, enriched_features
        )

    def _enrich_features(self, features: UserFeatures, event: FraudEvent) -> dict:
        """將事件資訊與歷史特徵合併"""
        f = features.dict()
        # 注入事件即時特徵
        f["is_new_device"] = event.device_id not in (features.dict().get("known_devices") or [])
        f["event_amount"] = event.payload.get("amount", 0)
        f["event_type"] = event.event_type
        f["hour_of_day"] = datetime.utcnow().hour
        return f

    async def _call_rule_engine(self, event: FraudEvent, features: dict) -> dict:
        try:
            resp = await self.http_client.post(
                f"{RULE_ENGINE_URL}/evaluate",
                json={"event": event.dict(), "features": features}
            )
            self._rule_engine_healthy = True
            return resp.json()
        except Exception as e:
            self._rule_engine_healthy = False
            logger.warning(f"規則引擎呼叫失敗，降級處理: {e}")
            return {"triggered": False, "rule_name": None}

    async def _call_ml_inference(self, features: dict) -> dict:
        try:
            resp = await self.http_client.post(
                f"{ML_INFERENCE_URL}/predict",
                json={"features": features}
            )
            self._ml_healthy = True
            return resp.json()
        except Exception as e:
            self._ml_healthy = False
            logger.warning(f"ML 推論呼叫失敗，使用預設分數: {e}")
            return {"risk_score": 0.5, "top_features": {}, "model_version": "fallback"}

    def _make_decision(
        self, decision_id, event, rule_result, ml_result, features
    ) -> DecisionResponse:
        """
        決策邏輯：
        - 規則命中 → 直接執行（優先）
        - 風險分數 > 0.85 → 阻擋
        - 風險分數 0.6~0.85 → 二次驗證
        - 風險分數 < 0.6 → 放行
        """
        # 規則引擎優先
        if isinstance(rule_result, dict) and rule_result.get("triggered"):
            rule_name = rule_result["rule_name"]
            risk_score = rule_result.get("risk_score", 1.0)
            decision = Decision(rule_result.get("decision", "block"))
            return DecisionResponse(
                decision_id=decision_id,
                user_id=event.user_id,
                decision=decision,
                risk_score=risk_score,
                rule_triggered=rule_name,
                message=f"規則觸發: {rule_name}"
            )

        # ML 分數決策
        risk_score = ml_result.get("risk_score", 0.5) if isinstance(ml_result, dict) else 0.5
        top_features = ml_result.get("top_features", {}) if isinstance(ml_result, dict) else {}
        model_version = ml_result.get("model_version", "unknown") if isinstance(ml_result, dict) else "unknown"

        if risk_score > 0.85:
            decision = Decision.BLOCK
            message = "風險分數過高，交易已阻擋"
        elif risk_score > 0.6:
            decision = Decision.CHALLENGE
            message = "偵測到異常，請完成額外驗證"
        else:
            decision = Decision.ALLOW
            message = "正常交易"

        return DecisionResponse(
            decision_id=decision_id,
            user_id=event.user_id,
            decision=decision,
            risk_score=risk_score,
            top_features=top_features,
            model_version=model_version,
            message=message
        )

    async def record_feedback(self, decision_id: str, is_fraud: bool, reviewed_by: str):
        await self.feature_store.save_feedback(decision_id, is_fraud, reviewed_by)

    def rule_engine_status(self) -> str:
        return "healthy" if self._rule_engine_healthy else "degraded"

    def ml_inference_status(self) -> str:
        return "healthy" if self._ml_healthy else "degraded"
