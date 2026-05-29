"""
規則引擎單元測試
"""
import pytest
import sys
sys.path.insert(0, "services/rule-engine")
from rule_engine import RuleEngine


@pytest.fixture
def engine():
    e = RuleEngine()
    e.rules = e._default_rules()
    return e


def test_known_fraudster_blocked(engine):
    result = engine.evaluate(
        event={"event_type": "transaction", "payload": {"amount": 100}},
        features={"fraud_flag_count": 2, "tx_count_1h": 1, "refund_rate_30d": 0}
    )
    assert result["triggered"] is True
    assert result["decision"] == "block"
    assert result["rule_name"] == "known_fraudster"


def test_high_frequency_blocked(engine):
    result = engine.evaluate(
        event={"event_type": "transaction", "payload": {"amount": 500}},
        features={"tx_count_1h": 25, "fraud_flag_count": 0, "refund_rate_30d": 0}
    )
    assert result["triggered"] is True
    assert result["decision"] == "block"


def test_normal_user_not_triggered(engine):
    result = engine.evaluate(
        event={"event_type": "transaction", "payload": {"amount": 1000}},
        features={
            "tx_count_1h": 2, "fraud_flag_count": 0,
            "refund_rate_30d": 0.1, "distinct_devices_7d": 1,
            "geo_distance_km": 0, "is_new_country": False,
            "tx_amount_avg_30d": 5000
        }
    )
    assert result["triggered"] is False


def test_geo_velocity_challenge(engine):
    result = engine.evaluate(
        event={"event_type": "login", "payload": {}},
        features={
            "geo_distance_km": 5000, "is_new_country": True,
            "fraud_flag_count": 0, "tx_count_1h": 0
        }
    )
    assert result["triggered"] is True
    assert result["decision"] == "challenge"


def test_high_refund_rate_blocked(engine):
    result = engine.evaluate(
        event={"event_type": "refund", "payload": {}},
        features={
            "refund_rate_30d": 0.8, "refund_count_7d": 5,
            "fraud_flag_count": 0, "tx_count_1h": 0
        }
    )
    assert result["triggered"] is True
    assert result["decision"] == "block"
