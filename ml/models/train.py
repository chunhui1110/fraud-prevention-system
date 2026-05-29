"""
模型訓練腳本
XGBoost + Isolation Forest，整合 MLflow 實驗追蹤
"""
import pandas as pd
import numpy as np
import mlflow
import mlflow.xgboost
import joblib
import os
import logging
from sklearn.model_selection import train_test_split
from sklearn.ensemble import IsolationForest
from sklearn.metrics import (
    precision_score, recall_score, f1_score,
    roc_auc_score, confusion_matrix
)
from xgboost import XGBClassifier

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# 效能門檻（未達標則不部署）
MIN_RECALL = 0.85
MIN_PRECISION = 0.70
MIN_AUC = 0.90

FEATURE_COLUMNS = [
    "tx_count_1h", "tx_count_24h", "tx_amount_24h",
    "tx_amount_avg_30d", "tx_amount_std_30d",
    "refund_count_7d", "refund_rate_30d",
    "distinct_ips_7d", "distinct_devices_7d",
    "fraud_flag_count", "last_risk_score",
    "geo_distance_km", "is_new_device", "is_new_country",
    "event_amount", "hour_of_day",
]


def load_training_data(data_path: str) -> pd.DataFrame:
    """載入並驗證訓練資料"""
    df = pd.read_parquet(data_path)
    logger.info(f"載入 {len(df)} 筆資料，詐騙比例: {df['is_fraud'].mean():.2%}")

    # 基本資料品質檢查
    assert df[FEATURE_COLUMNS].isnull().sum().sum() == 0, "特徵欄位有缺失值"
    assert df["is_fraud"].nunique() == 2, "標籤欄位格式異常"
    return df


def train_xgboost(X_train, y_train, params: dict = None) -> XGBClassifier:
    default_params = {
        "n_estimators": 300,
        "max_depth": 6,
        "learning_rate": 0.05,
        "subsample": 0.8,
        "colsample_bytree": 0.8,
        "scale_pos_weight": (y_train == 0).sum() / (y_train == 1).sum(),  # 處理類別不平衡
        "eval_metric": "auc",
        "random_state": 42,
    }
    if params:
        default_params.update(params)

    model = XGBClassifier(**default_params)
    model.fit(
        X_train, y_train,
        eval_set=[(X_train, y_train)],
        verbose=False
    )
    return model


def train_isolation_forest(X_train) -> IsolationForest:
    """無監督異常偵測，不需要標籤"""
    model = IsolationForest(
        n_estimators=100,
        contamination=0.05,  # 預期 5% 為異常
        random_state=42,
        n_jobs=-1
    )
    model.fit(X_train)
    return model


def evaluate_model(model, X_test, y_test) -> dict:
    y_pred = model.predict(X_test)
    y_prob = model.predict_proba(X_test)[:, 1]

    metrics = {
        "precision": precision_score(y_test, y_pred),
        "recall": recall_score(y_test, y_pred),
        "f1": f1_score(y_test, y_pred),
        "auc_roc": roc_auc_score(y_test, y_prob),
        "false_positive_rate": (
            confusion_matrix(y_test, y_pred)[0][1] /
            (confusion_matrix(y_test, y_pred)[0].sum())
        ),
    }
    return metrics


def run_training_pipeline(data_path: str, model_output_dir: str = "/models"):
    mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", "http://mlflow:5000"))
    mlflow.set_experiment("fraud-detection")

    with mlflow.start_run() as run:
        logger.info(f"開始訓練，Run ID: {run.info.run_id}")

        # 1. 載入資料
        df = load_training_data(data_path)
        X = df[FEATURE_COLUMNS].values
        y = df["is_fraud"].values
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, stratify=y, random_state=42
        )

        # 2. 訓練 XGBoost
        logger.info("訓練 XGBoost...")
        xgb_model = train_xgboost(X_train, y_train)
        metrics = evaluate_model(xgb_model, X_test, y_test)
        mlflow.log_metrics(metrics)

        logger.info(f"模型指標: {metrics}")

        # 3. 效能門檻檢查
        if metrics["recall"] < MIN_RECALL:
            raise ValueError(f"Recall {metrics['recall']:.3f} 未達門檻 {MIN_RECALL}")
        if metrics["auc_roc"] < MIN_AUC:
            raise ValueError(f"AUC {metrics['auc_roc']:.3f} 未達門檻 {MIN_AUC}")

        # 4. 訓練 Isolation Forest
        logger.info("訓練 Isolation Forest...")
        iso_model = train_isolation_forest(X_train)

        # 5. 儲存模型
        os.makedirs(model_output_dir, exist_ok=True)
        joblib.dump(xgb_model, os.path.join(model_output_dir, "xgb_fraud_model.pkl"))
        joblib.dump(iso_model, os.path.join(model_output_dir, "isolation_forest.pkl"))

        version = run.info.run_id[:8]
        with open(os.path.join(model_output_dir, "model_version.txt"), "w") as f:
            f.write(version)

        # 6. 註冊到 MLflow Model Registry
        mlflow.xgboost.log_model(
            xgb_model,
            "xgb_fraud_model",
            registered_model_name="fraud_detector_xgb"
        )

        logger.info(f"✅ 訓練完成，模型版本: {version}")
        return metrics


if __name__ == "__main__":
    import sys
    data_path = sys.argv[1] if len(sys.argv) > 1 else "data/training_data.parquet"
    run_training_pipeline(data_path)
