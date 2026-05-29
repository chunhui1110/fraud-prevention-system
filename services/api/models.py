"""
資料模型定義 - Pydantic schemas
"""
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from datetime import datetime
from enum import Enum


class EventType(str, Enum):
    LOGIN = "login"
    TRANSACTION = "transaction"
    REFUND = "refund"
    BONUS_CLAIM = "bonus_claim"
    WITHDRAWAL = "withdrawal"


class Decision(str, Enum):
    ALLOW = "allow"
    CHALLENGE = "challenge"   # 觸發二次驗證
    BLOCK = "block"


class FraudEvent(BaseModel):
    user_id: str = Field(..., description="用戶唯一識別碼")
    event_type: EventType
    event_time: datetime = Field(default_factory=datetime.utcnow)
    ip_address: Optional[str] = None
    device_id: Optional[str] = None
    geo_country: Optional[str] = None
    geo_city: Optional[str] = None
    session_id: Optional[str] = None
    payload: Dict[str, Any] = Field(default_factory=dict)

    class Config:
        json_schema_extra = {
            "example": {
                "user_id": "user_abc123",
                "event_type": "transaction",
                "ip_address": "203.0.113.1",
                "device_id": "device_xyz789",
                "geo_country": "TW",
                "payload": {
                    "amount": 50000,
                    "currency": "TWD",
                    "merchant_id": "merchant_001"
                }
            }
        }


class DecisionResponse(BaseModel):
    decision_id: str
    user_id: str
    decision: Decision
    risk_score: float = Field(..., ge=0.0, le=1.0)
    rule_triggered: Optional[str] = None
    top_features: Optional[Dict[str, float]] = None
    model_version: Optional[str] = None
    decided_at: datetime = Field(default_factory=datetime.utcnow)
    message: Optional[str] = None


class HealthResponse(BaseModel):
    status: str
    version: str
    components: Dict[str, str]


class UserFeatures(BaseModel):
    user_id: str
    tx_count_1h: int = 0
    tx_count_24h: int = 0
    tx_amount_24h: float = 0.0
    tx_amount_avg_30d: float = 0.0
    tx_amount_std_30d: float = 0.0
    refund_count_7d: int = 0
    refund_rate_30d: float = 0.0
    distinct_ips_7d: int = 0
    distinct_devices_7d: int = 0
    fraud_flag_count: int = 0
    last_risk_score: float = 0.0
    geo_distance_km: float = 0.0    # 與上次登入地理距離
    is_new_device: bool = False
    is_new_country: bool = False
