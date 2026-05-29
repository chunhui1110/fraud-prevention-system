"""
規則引擎核心邏輯
規則以 YAML 定義，可動態載入
"""
import yaml
import os
import logging
from typing import List, Dict, Any, Optional
from dataclasses import dataclass

logger = logging.getLogger(__name__)
RULES_FILE = os.getenv("RULES_FILE", "rules.yaml")


@dataclass
class Rule:
    name: str
    description: str
    condition: str          # Python 表達式字串
    decision: str           # block / challenge / allow
    risk_score: float
    enabled: bool = True
    priority: int = 0       # 數字越大優先級越高


class RuleEngine:
    def __init__(self):
        self.rules: List[Rule] = []

    async def load_rules(self):
        try:
            with open(RULES_FILE, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
            self.rules = [Rule(**r) for r in data["rules"] if r.get("enabled", True)]
            self.rules.sort(key=lambda r: r.priority, reverse=True)
            logger.info(f"載入 {len(self.rules)} 條規則")
        except FileNotFoundError:
            logger.warning(f"找不到規則檔案 {RULES_FILE}，使用預設規則")
            self.rules = self._default_rules()

    def evaluate(self, event: dict, features: dict) -> dict:
        """
        逐條評估規則，命中第一條即返回
        """
        context = {**features, **event, "payload": event.get("payload", {})}

        for rule in self.rules:
            try:
                if eval(rule.condition, {"__builtins__": {}}, context):
                    logger.info(f"規則命中: {rule.name}")
                    return {
                        "triggered": True,
                        "rule_name": rule.name,
                        "decision": rule.decision,
                        "risk_score": rule.risk_score,
                        "description": rule.description
                    }
            except Exception as e:
                logger.warning(f"規則 {rule.name} 評估失敗: {e}")

        return {"triggered": False}

    def list_rules(self) -> List[dict]:
        return [
            {
                "name": r.name,
                "description": r.description,
                "decision": r.decision,
                "enabled": r.enabled,
                "priority": r.priority
            }
            for r in self.rules
        ]

    def _default_rules(self) -> List[Rule]:
        return [
            Rule(
                name="high_frequency_transaction",
                description="1小時內交易超過20次",
                condition="tx_count_1h > 20",
                decision="block",
                risk_score=0.95,
                priority=100
            ),
            Rule(
                name="new_account_large_transaction",
                description="新帳號（30天內）大額交易",
                condition="fraud_flag_count == 0 and payload.get('amount', 0) > 100000",
                decision="challenge",
                risk_score=0.75,
                priority=90
            ),
            Rule(
                name="high_refund_rate",
                description="退款率超過50%",
                condition="refund_rate_30d > 0.5 and refund_count_7d > 3",
                decision="block",
                risk_score=0.90,
                priority=85
            ),
            Rule(
                name="geo_velocity_anomaly",
                description="地理位移異常：短時間跨越大距離",
                condition="geo_distance_km > 3000 and is_new_country == True",
                decision="challenge",
                risk_score=0.80,
                priority=80
            ),
            Rule(
                name="multiple_devices",
                description="7天內使用5個以上不同裝置",
                condition="distinct_devices_7d > 5",
                decision="challenge",
                risk_score=0.65,
                priority=70
            ),
            Rule(
                name="known_fraudster",
                description="歷史詐騙標記用戶",
                condition="fraud_flag_count >= 2",
                decision="block",
                risk_score=1.0,
                priority=150
            ),
        ]
