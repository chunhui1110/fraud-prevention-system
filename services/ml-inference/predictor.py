"""
ML 模型推論核心
XGBoost（監督式）+ Isolation Forest（無監督異常偵測）組合
"""
import numpy as np
import joblib
import os
import logging
from typing import Dict, Any, Tuple

logger = logging.getLogger(__name__)

MODEL_DIR = os.getenv("MODEL_DIR", "/models")
FEATURE_COLUMNS = [
    "tx_count_1h",
    "tx_count_24h",
    "tx_amount_24h",
    "tx_amount_avg_30d",
    "tx_amount_std_30d",
    "refund_count_7d",
    "refund_rate_30d",
    "distinct_ips_7d",
    "distinct_devices_7d",
    "fraud_flag_count",
    "last_risk_score",
    "geo_distance_km",
    "is_new_device",
    "is_new_country",
    "event_amount",
    "hour_of_day",
]


class FraudPredictor:
    def __init__(self):
        self.xgb_model = None
        self.iso_forest = None
        self.model_version = "not_loaded"
        self._loaded = False

    def load_models(self):
        xgb_path = os.path.join(MODEL_DIR, "xgb_fraud_model.pkl")
        iso_path = os.path.join(MODEL_DIR, "isolation_forest.pkl")

        try:
            self.xgb_model = joblib.load(xgb_path)
            self.iso_forest = joblib.load(iso_path)
            self.model_version = self._read_version()
            self._loaded = True
            logger.info(f"✅ 模型載入成功，版本: {self.model_version}")
        except FileNotFoundError:
            logger.warning("⚠️ 模型檔案不存在，使用規則引擎降級模式")
            self._loaded = False

    def predict(self, features: Dict[str, Any]) -> Dict:
        feature_vector = self._extract_features(features)

        if not self._loaded:
            return self._fallback_prediction(features)

        # XGBoost 監督式預測
        xgb_prob = float(self.xgb_model.predict_proba([feature_vector])[0][1])

        # Isolation Forest 異常分數（-1 = 異常，1 = 正常）
        iso_score = float(self.iso_forest.decision_function([feature_vector])[0])
        # 轉換為 0~1 分數（分數越低越異常）
        iso_anomaly_score = max(0.0, min(1.0, (iso_score + 0.5) / 1.0))
        iso_risk = 1.0 - iso_anomaly_score

        # 加權融合：XGBoost 60% + IsolationForest 40%
        combined_score = 0.6 * xgb_prob + 0.4 * iso_risk
        combined_score = round(max(0.0, min(1.0, combined_score)), 4)

        # 特徵重要性（簡化版 SHAP）
        top_features = self._get_top_features(feature_vector)

        return {
            "risk_score": combined_score,
            "xgb_score": round(xgb_prob, 4),
            "isolation_score": round(iso_risk, 4),
            "top_features": top_features,
            "model_version": self.model_version
        }

    def _extract_features(self, features: Dict) -> list:
        vector = []
        for col in FEATURE_COLUMNS:
            val = features.get(col, 0)
            if isinstance(val, bool):
                val = int(val)
            vector.append(float(val or 0))
        return vector

    def _get_top_features(self, vector: list) -> Dict[str, float]:
        if not self._loaded or not hasattr(self.xgb_model, "feature_importances_"):
            return {}
        importances = self.xgb_model.feature_importances_
        feature_scores = {
            FEATURE_COLUMNS[i]: round(float(importances[i] * vector[i]), 4)
            for i in range(len(FEATURE_COLUMNS))
        }
        # 回傳貢獻最高的前 5 個特徵
        top5 = sorted(feature_scores.items(), key=lambda x: abs(x[1]), reverse=True)[:5]
        return dict(top5)

    def _fallback_prediction(self, features: dict) -> Dict:
        """模型未載入時的降級邏輯"""
        risk_score = min(1.0, (
            features.get("fraud_flag_count", 0) * 0.3 +
            features.get("refund_rate_30d", 0) * 0.4 +
            (0.3 if features.get("is_new_device") else 0)
        ))
        return {
            "risk_score": round(risk_score, 4),
            "top_features": {},
            "model_version": "fallback_heuristic"
        }

    def _read_version(self) -> str:
        version_file = os.path.join(MODEL_DIR, "model_version.txt")
        try:
            with open(version_file) as f:
                return f.read().strip()
        except FileNotFoundError:
            return "1.0.0"

    def model_info(self) -> Dict:
        return {
            "loaded": self._loaded,
            "version": self.model_version,
            "features": FEATURE_COLUMNS,
            "model_dir": MODEL_DIR
        }
