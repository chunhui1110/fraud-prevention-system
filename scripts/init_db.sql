-- 智慧防詐系統 資料庫初始化腳本

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- 用戶表
CREATE TABLE IF NOT EXISTS users (
    user_id        UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    email          VARCHAR(255) UNIQUE NOT NULL,
    phone          VARCHAR(20),
    kyc_level      SMALLINT DEFAULT 0,
    risk_score     FLOAT DEFAULT 0.0,
    risk_label     VARCHAR(20) DEFAULT 'normal',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_login_at  TIMESTAMPTZ,
    metadata       JSONB
);

-- 事件表（核心，只增不改）
CREATE TABLE IF NOT EXISTS events (
    event_id       UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id        UUID REFERENCES users(user_id),
    event_type     VARCHAR(50) NOT NULL,
    event_time     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ip_address     INET,
    device_id      VARCHAR(255),
    geo_country    CHAR(2),
    geo_city       VARCHAR(100),
    payload        JSONB NOT NULL DEFAULT '{}',
    session_id     UUID
);
CREATE INDEX IF NOT EXISTS idx_events_user_time ON events(user_id, event_time DESC);
CREATE INDEX IF NOT EXISTS idx_events_type_time ON events(event_type, event_time DESC);

-- 用戶特徵表（預計算，每小時更新）
CREATE TABLE IF NOT EXISTS user_features (
    user_id              UUID PRIMARY KEY REFERENCES users(user_id),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    tx_count_1h          INT DEFAULT 0,
    tx_count_24h         INT DEFAULT 0,
    tx_amount_24h        DECIMAL(15,2) DEFAULT 0,
    tx_amount_avg_30d    DECIMAL(15,2) DEFAULT 0,
    tx_amount_std_30d    DECIMAL(15,2) DEFAULT 0,
    refund_count_7d      INT DEFAULT 0,
    refund_rate_30d      FLOAT DEFAULT 0,
    distinct_ips_7d      INT DEFAULT 0,
    distinct_devices_7d  INT DEFAULT 0,
    fraud_flag_count     INT DEFAULT 0,
    last_risk_score      FLOAT DEFAULT 0
);

-- 風險決策表（稽核日誌）
CREATE TABLE IF NOT EXISTS risk_decisions (
    decision_id      UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    event_id         UUID,
    user_id          UUID,
    decided_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decision         VARCHAR(20) NOT NULL,
    risk_score       FLOAT NOT NULL,
    rule_triggered   VARCHAR(100),
    top_features     JSONB,
    model_version    VARCHAR(50),
    reviewed_by      VARCHAR(100),
    review_result    VARCHAR(20),
    review_at        TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_decisions_user ON risk_decisions(user_id, decided_at DESC);

-- 確認詐騙案件表
CREATE TABLE IF NOT EXISTS fraud_cases (
    case_id        UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id        UUID REFERENCES users(user_id),
    fraud_type     VARCHAR(50) NOT NULL,
    detected_by    VARCHAR(20) NOT NULL,
    confirmed_at   TIMESTAMPTZ,
    confirmed_by   VARCHAR(100),
    related_events UUID[],
    loss_amount    DECIMAL(15,2),
    notes          TEXT
);

-- 測試資料
INSERT INTO users (user_id, email, kyc_level) VALUES
    ('00000000-0000-0000-0000-000000000001', 'test_normal@example.com', 2),
    ('00000000-0000-0000-0000-000000000002', 'test_suspicious@example.com', 1)
ON CONFLICT DO NOTHING;

-- MLflow 資料庫
CREATE DATABASE mlflow_db;
