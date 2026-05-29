"""
智慧防詐系統 - 輕量單檔版
不需要 Docker / Redis / Kafka
使用 SQLite 本地儲存，直接 python app.py 啟動
"""
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any
from datetime import datetime
from enum import Enum
import sqlite3
import uuid
import math
import os
import uvicorn

# ─── 資料模型 ────────────────────────────────────────────

class EventType(str, Enum):
    LOGIN = "login"
    TRANSACTION = "transaction"
    REFUND = "refund"
    BONUS_CLAIM = "bonus_claim"
    WITHDRAWAL = "withdrawal"

class FraudEvent(BaseModel):
    user_id: str
    event_type: EventType
    ip_address: Optional[str] = None
    device_id: Optional[str] = None
    geo_country: Optional[str] = None
    payload: Dict[str, Any] = Field(default_factory=dict)

    class Config:
        json_schema_extra = {
            "example": {
                "user_id": "user_001",
                "event_type": "transaction",
                "ip_address": "203.0.113.1",
                "device_id": "device_abc",
                "geo_country": "TW",
                "payload": {"amount": 50000, "currency": "TWD"}
            }
        }

# ─── 資料庫（SQLite）────────────────────────────────────

DB_PATH = "fraud_system.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS events (
            event_id    TEXT PRIMARY KEY,
            user_id     TEXT NOT NULL,
            event_type  TEXT NOT NULL,
            event_time  TEXT NOT NULL,
            ip_address  TEXT,
            device_id   TEXT,
            geo_country TEXT,
            amount      REAL DEFAULT 0,
            payload     TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS risk_decisions (
            decision_id   TEXT PRIMARY KEY,
            user_id       TEXT NOT NULL,
            event_type    TEXT NOT NULL,
            decided_at    TEXT NOT NULL,
            decision      TEXT NOT NULL,
            risk_score    REAL NOT NULL,
            rule_triggered TEXT,
            reason        TEXT
        )
    """)
    conn.commit()
    conn.close()

def save_event(event: FraudEvent, event_id: str):
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?)
    """, (
        event_id, event.user_id, event.event_type,
        datetime.utcnow().isoformat(),
        event.ip_address, event.device_id, event.geo_country,
        event.payload.get("amount", 0),
        str(event.payload)
    ))
    conn.commit()
    conn.close()

def save_decision(decision_id, user_id, event_type, decision, risk_score, rule_triggered, reason):
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        INSERT INTO risk_decisions VALUES (?,?,?,?,?,?,?,?)
    """, (decision_id, user_id, event_type,
          datetime.utcnow().isoformat(),
          decision, risk_score, rule_triggered, reason))
    conn.commit()
    conn.close()

def get_user_stats(user_id: str) -> dict:
    """從 SQLite 計算用戶特徵"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    now = datetime.utcnow().isoformat()

    # 過去1小時交易次數
    tx_1h = conn.execute("""
        SELECT COUNT(*) as cnt FROM events
        WHERE user_id=? AND event_type='transaction'
        AND event_time > datetime('now', '-1 hour')
    """, (user_id,)).fetchone()["cnt"]

    # 過去24小時交易次數
    tx_24h = conn.execute("""
        SELECT COUNT(*) as cnt FROM events
        WHERE user_id=? AND event_type='transaction'
        AND event_time > datetime('now', '-24 hours')
    """, (user_id,)).fetchone()["cnt"]

    # 過去30天平均交易金額
    tx_avg = conn.execute("""
        SELECT AVG(amount) as avg FROM events
        WHERE user_id=? AND event_type='transaction'
        AND event_time > datetime('now', '-30 days')
        AND amount > 0
    """, (user_id,)).fetchone()["avg"] or 0

    # 過去7天退款次數
    refund_7d = conn.execute("""
        SELECT COUNT(*) as cnt FROM events
        WHERE user_id=? AND event_type='refund'
        AND event_time > datetime('now', '-7 days')
    """, (user_id,)).fetchone()["cnt"]

    # 過去30天退款率
    total_tx = conn.execute("""
        SELECT COUNT(*) as cnt FROM events
        WHERE user_id=? AND event_type='transaction'
        AND event_time > datetime('now', '-30 days')
    """, (user_id,)).fetchone()["cnt"]

    total_refund = conn.execute("""
        SELECT COUNT(*) as cnt FROM events
        WHERE user_id=? AND event_type='refund'
        AND event_time > datetime('now', '-30 days')
    """, (user_id,)).fetchone()["cnt"]

    refund_rate = (total_refund / total_tx) if total_tx > 0 else 0

    # 過去7天不同IP數
    distinct_ips = conn.execute("""
        SELECT COUNT(DISTINCT ip_address) as cnt FROM events
        WHERE user_id=? AND event_time > datetime('now', '-7 days')
        AND ip_address IS NOT NULL
    """, (user_id,)).fetchone()["cnt"]

    # 歷史阻擋次數
    block_count = conn.execute("""
        SELECT COUNT(*) as cnt FROM risk_decisions
        WHERE user_id=? AND decision='block'
    """, (user_id,)).fetchone()["cnt"]

    # 是否為新裝置
    last_device = conn.execute("""
        SELECT device_id FROM events
        WHERE user_id=? AND device_id IS NOT NULL
        ORDER BY event_time DESC LIMIT 5
    """, (user_id,)).fetchall()
    known_devices = {r["device_id"] for r in last_device}

    conn.close()
    return {
        "tx_count_1h": tx_1h,
        "tx_count_24h": tx_24h,
        "tx_amount_avg_30d": tx_avg,
        "refund_count_7d": refund_7d,
        "refund_rate_30d": refund_rate,
        "distinct_ips_7d": distinct_ips,
        "fraud_flag_count": block_count,
        "known_devices": known_devices,
    }

# ─── 規則引擎 ────────────────────────────────────────────

RULES = [
    {
        "name": "known_fraudster",
        "desc": "歷史確認詐騙用戶",
        "check": lambda f, e: f["fraud_flag_count"] >= 2,
        "decision": "block", "score": 1.0, "priority": 150
    },
    {
        "name": "high_frequency_transaction",
        "desc": "1小時內交易超過20次",
        "check": lambda f, e: f["tx_count_1h"] > 20,
        "decision": "block", "score": 0.95, "priority": 100
    },
    {
        "name": "structuring_detection",
        "desc": "疑似結構化拆分洗錢",
        "check": lambda f, e: (
            f["tx_count_1h"] > 5 and
            90000 < e.payload.get("amount", 0) < 100000
        ),
        "decision": "block", "score": 0.92, "priority": 95
    },
    {
        "name": "high_refund_rate",
        "desc": "退款率超過50%且7天退款超過3次",
        "check": lambda f, e: f["refund_rate_30d"] > 0.5 and f["refund_count_7d"] > 3,
        "decision": "block", "score": 0.90, "priority": 85
    },
    {
        "name": "amount_spike",
        "desc": "單筆金額超過30天平均10倍",
        "check": lambda f, e: (
            f["tx_amount_avg_30d"] > 0 and
            e.payload.get("amount", 0) > f["tx_amount_avg_30d"] * 10
        ),
        "decision": "challenge", "score": 0.75, "priority": 75
    },
    {
        "name": "multiple_ips",
        "desc": "7天內使用超過8個不同IP",
        "check": lambda f, e: f["distinct_ips_7d"] > 8,
        "decision": "challenge", "score": 0.65, "priority": 70
    },
    {
        "name": "new_account_large_tx",
        "desc": "無歷史紀錄帳號大額交易",
        "check": lambda f, e: (
            f["tx_count_24h"] == 0 and
            f["fraud_flag_count"] == 0 and
            e.payload.get("amount", 0) > 100000
        ),
        "decision": "challenge", "score": 0.70, "priority": 60
    },
]

def run_rule_engine(features: dict, event: FraudEvent):
    rules_sorted = sorted(RULES, key=lambda r: r["priority"], reverse=True)
    for rule in rules_sorted:
        try:
            if rule["check"](features, event):
                return {
                    "triggered": True,
                    "rule_name": rule["name"],
                    "description": rule["desc"],
                    "decision": rule["decision"],
                    "score": rule["score"],
                }
        except Exception:
            continue
    return {"triggered": False}

# ─── ML 推論（啟發式降級版）────────────────────────────────

def ml_predict(features: dict, event: FraudEvent) -> dict:
    """
    不需要預訓練模型的啟發式風險評分
    模擬 XGBoost + Isolation Forest 的輸出
    """
    score = 0.0
    top_features = {}

    # 特徵 1：高頻交易
    if features["tx_count_1h"] > 0:
        contrib = min(0.3, features["tx_count_1h"] / 20 * 0.3)
        score += contrib
        top_features["tx_count_1h"] = round(contrib, 3)

    # 特徵 2：金額異常（與歷史均值比較）
    avg = features["tx_amount_avg_30d"]
    amount = event.payload.get("amount", 0)
    if avg > 0 and amount > avg:
        ratio = min(amount / avg, 20) / 20
        contrib = ratio * 0.25
        score += contrib
        top_features["amount_vs_avg"] = round(contrib, 3)

    # 特徵 3：退款行為
    if features["refund_rate_30d"] > 0:
        contrib = min(features["refund_rate_30d"], 1.0) * 0.2
        score += contrib
        top_features["refund_rate_30d"] = round(contrib, 3)

    # 特徵 4：多 IP 異常
    if features["distinct_ips_7d"] > 2:
        contrib = min(features["distinct_ips_7d"] / 10, 1.0) * 0.15
        score += contrib
        top_features["distinct_ips_7d"] = round(contrib, 3)

    # 特徵 5：歷史詐騙記錄
    if features["fraud_flag_count"] > 0:
        contrib = min(features["fraud_flag_count"] / 3, 1.0) * 0.25
        score += contrib
        top_features["fraud_flag_count"] = round(contrib, 3)

    # 新裝置輕微加分
    if event.device_id and event.device_id not in features.get("known_devices", set()):
        score += 0.05
        top_features["new_device"] = 0.05

    score = round(min(score, 1.0), 4)
    top_features_sorted = dict(
        sorted(top_features.items(), key=lambda x: x[1], reverse=True)[:5]
    )

    return {
        "risk_score": score,
        "top_features": top_features_sorted,
        "model_version": "heuristic_v1.0"
    }

# ─── 決策協調 ─────────────────────────────────────────────

def make_decision(event: FraudEvent) -> dict:
    features = get_user_stats(event.user_id)

    # 規則引擎優先
    rule_result = run_rule_engine(features, event)
    if rule_result["triggered"]:
        return {
            "decision": rule_result["decision"],
            "risk_score": rule_result["score"],
            "rule_triggered": rule_result["rule_name"],
            "reason": rule_result["description"],
            "top_features": None,
            "model_version": "rule_engine",
        }

    # ML 推論
    ml_result = ml_predict(features, event)
    risk_score = ml_result["risk_score"]

    if risk_score > 0.75:
        decision, reason = "block", "ML 模型偵測到高風險行為"
    elif risk_score > 0.5:
        decision, reason = "challenge", "偵測到異常，請完成額外驗證"
    else:
        decision, reason = "allow", "正常交易"

    return {
        "decision": decision,
        "risk_score": risk_score,
        "rule_triggered": None,
        "reason": reason,
        "top_features": ml_result["top_features"],
        "model_version": ml_result["model_version"],
    }

# ─── FastAPI 應用 ─────────────────────────────────────────

app = FastAPI(
    title="智慧防詐系統",
    description="即時詐騙偵測 API（輕量版）",
    version="1.0.0"
)

@app.on_event("startup")
def startup():
    init_db()
    print("✅ 防詐系統啟動成功")
    print("📖 API 文件：http://localhost:8000/docs")
    print("🖥️  監控介面：http://localhost:8000/dashboard")

@app.get("/", response_class=HTMLResponse)
def root():
    return """
    <html><body style="font-family:sans-serif;max-width:600px;margin:50px auto">
    <h1>🛡️ 智慧防詐系統</h1>
    <p>系統運行中</p>
    <ul>
        <li><a href="/docs">📖 API 互動文件（Swagger UI）</a></li>
        <li><a href="/dashboard">🖥️ 即時監控儀表板</a></li>
        <li><a href="/health">❤️ 健康檢查</a></li>
        <li><a href="/v1/stats">📊 系統統計</a></li>
    </ul>
    </body></html>
    """

@app.get("/health")
def health():
    return {"status": "healthy", "version": "1.0.0", "db": DB_PATH}

@app.post("/v1/events/evaluate")
def evaluate_event(event: FraudEvent):
    """接收業務事件，回傳即時風險決策"""
    event_id = str(uuid.uuid4())
    decision_id = str(uuid.uuid4())

    save_event(event, event_id)
    result = make_decision(event)
    save_decision(
        decision_id, event.user_id, event.event_type,
        result["decision"], result["risk_score"],
        result["rule_triggered"], result["reason"]
    )

    ICONS = {"allow": "✅", "challenge": "⚠️", "block": "🚫"}
    return {
        "decision_id": decision_id,
        "user_id": event.user_id,
        "decision": result["decision"],
        "icon": ICONS[result["decision"]],
        "risk_score": result["risk_score"],
        "rule_triggered": result["rule_triggered"],
        "reason": result["reason"],
        "top_features": result["top_features"],
        "model_version": result["model_version"],
        "decided_at": datetime.utcnow().isoformat(),
    }

@app.get("/v1/stats")
def get_stats():
    """系統統計資料"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    total = conn.execute("SELECT COUNT(*) as cnt FROM risk_decisions").fetchone()["cnt"]
    by_decision = conn.execute("""
        SELECT decision, COUNT(*) as cnt FROM risk_decisions GROUP BY decision
    """).fetchall()
    recent = conn.execute("""
        SELECT user_id, event_type, decision, risk_score, decided_at
        FROM risk_decisions ORDER BY decided_at DESC LIMIT 10
    """).fetchall()
    conn.close()

    return {
        "total_decisions": total,
        "breakdown": {r["decision"]: r["cnt"] for r in by_decision},
        "recent_decisions": [dict(r) for r in recent],
    }

@app.get("/v1/rules")
def list_rules():
    """列出所有規則"""
    return [{"name": r["name"], "description": r["desc"],
             "decision": r["decision"], "priority": r["priority"]} for r in RULES]

@app.get("/dashboard", response_class=HTMLResponse)
def dashboard():
    """簡易監控儀表板"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    total = conn.execute("SELECT COUNT(*) as cnt FROM risk_decisions").fetchone()["cnt"]
    by_dec = conn.execute("SELECT decision, COUNT(*) as cnt FROM risk_decisions GROUP BY decision").fetchall()
    recent = conn.execute("""
        SELECT user_id, event_type, decision, risk_score, decided_at
        FROM risk_decisions ORDER BY decided_at DESC LIMIT 20
    """).fetchall()
    conn.close()

    breakdown = {r["decision"]: r["cnt"] for r in by_dec}
    allow_cnt  = breakdown.get("allow", 0)
    challenge_cnt = breakdown.get("challenge", 0)
    block_cnt  = breakdown.get("block", 0)

    rows = ""
    for r in recent:
        color = {"allow": "#d4edda", "challenge": "#fff3cd", "block": "#f8d7da"}.get(r["decision"], "#fff")
        icon  = {"allow": "✅", "challenge": "⚠️", "block": "🚫"}.get(r["decision"], "")
        rows += f"""<tr style="background:{color}">
            <td>{r['user_id']}</td><td>{r['event_type']}</td>
            <td>{icon} {r['decision']}</td>
            <td>{r['risk_score']:.3f}</td>
            <td>{r['decided_at'][:19]}</td>
        </tr>"""

    return f"""
    <html><head>
    <meta charset="utf-8">
    <meta http-equiv="refresh" content="10">
    <title>防詐系統儀表板</title>
    <style>
        body {{ font-family: sans-serif; margin: 30px; background: #f5f5f5; }}
        .cards {{ display: flex; gap: 20px; margin-bottom: 30px; }}
        .card {{ background: white; border-radius: 8px; padding: 20px 30px;
                 box-shadow: 0 2px 4px rgba(0,0,0,0.1); text-align: center; min-width: 150px; }}
        .card h2 {{ margin: 0; font-size: 2.5em; }}
        .card p {{ margin: 5px 0 0; color: #666; }}
        table {{ width: 100%; border-collapse: collapse; background: white;
                 border-radius: 8px; overflow: hidden; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }}
        th {{ background: #343a40; color: white; padding: 12px; text-align: left; }}
        td {{ padding: 10px 12px; border-bottom: 1px solid #eee; }}
        h1 {{ color: #343a40; }}
        .note {{ color: #999; font-size: 0.85em; }}
    </style>
    </head><body>
    <h1>🛡️ 智慧防詐系統 - 即時監控儀表板</h1>
    <p class="note">每 10 秒自動更新</p>
    <div class="cards">
        <div class="card"><h2>{total}</h2><p>總決策數</p></div>
        <div class="card" style="border-top: 4px solid #28a745"><h2 style="color:#28a745">{allow_cnt}</h2><p>✅ 放行</p></div>
        <div class="card" style="border-top: 4px solid #ffc107"><h2 style="color:#ffc107">{challenge_cnt}</h2><p>⚠️ 驗證</p></div>
        <div class="card" style="border-top: 4px solid #dc3545"><h2 style="color:#dc3545">{block_cnt}</h2><p>🚫 阻擋</p></div>
    </div>
    <h2>最近 20 筆決策</h2>
    <table>
        <tr><th>用戶 ID</th><th>事件類型</th><th>決策</th><th>風險分數</th><th>時間</th></tr>
        {rows if rows else '<tr><td colspan="5" style="text-align:center;color:#999">尚無資料，請發送測試請求</td></tr>'}
    </table>
    <br>
    <p class="note">📖 <a href="/docs">API 文件</a> |
       發送測試：<code>POST /v1/events/evaluate</code></p>
    </body></html>
    """

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
