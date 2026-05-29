# 智慧防詐系統

結合 DevOps 流程與雲端部署架構的即時詐騙偵測系統。

## 系統架構

```
事件輸入 → Kafka → Feature Engine → Rule Engine + ML Inference → Decision → 監控回饋
```

## 專案結構

```
fraud-prevention-system/
├── services/
│   ├── api/              # FastAPI 主服務（決策協調）
│   ├── rule-engine/      # 規則引擎（動態熱更新）
│   ├── ml-inference/     # ML 推論（XGBoost + Isolation Forest）
│   └── feature-engine/   # 特徵工程服務
├── ml/
│   ├── models/           # 模型訓練腳本（MLflow）
│   └── features/         # 特徵計算 Pipeline
├── infrastructure/
│   ├── terraform/        # AWS 基礎設施（EKS/RDS/Redis/MSK）
│   ├── helm/             # Kubernetes 部署設定
│   └── docker/           # Dockerfiles
├── .github/workflows/    # CI/CD Pipeline
├── monitoring/           # Prometheus 告警規則 + Grafana
└── tests/                # 單元 / 整合 / Smoke 測試
```

## 本地開發環境

### 前置需求
- Docker Desktop
- Python 3.11+

### 啟動

```bash
# 啟動所有服務
docker-compose up -d

# 確認服務狀態
curl http://localhost:8000/health

# 測試詐騙偵測
curl -X POST http://localhost:8000/v1/events/evaluate \
  -H "Content-Type: application/json" \
  -d '{
    "user_id": "user_test_001",
    "event_type": "transaction",
    "ip_address": "203.0.113.1",
    "geo_country": "TW",
    "payload": {"amount": 50000, "currency": "TWD"}
  }'
```

### 服務端口

| 服務 | 端口 | 說明 |
|------|------|------|
| API | 8000 | 主要決策 API |
| Rule Engine | 8001 | 規則引擎 |
| ML Inference | 8002 | ML 推論 |
| Grafana | 3000 | 監控儀表板（帳號: admin/admin）|
| Prometheus | 9090 | 指標收集 |
| MLflow | 5000 | 模型實驗追蹤 |

## 執行測試

```bash
pip install pytest pytest-asyncio
pytest tests/unit -v
```

## 雲端部署（AWS）

```bash
# 初始化 Terraform
cd infrastructure/terraform
terraform init
terraform plan -var="environment=prod"
terraform apply

# 部署到 EKS
helm upgrade --install fraud-system ./infrastructure/helm/fraud-system \
  --namespace production \
  --set image.tag=latest
```

## CI/CD 流程

1. Push to main → 自動觸發 GitHub Actions
2. 單元測試 + 安全掃描
3. 建置 Docker Image → 推送 ECR
4. 部署 Staging → Smoke Test
5. 人工核准 → Canary 10% → 監控 15 分鐘 → 全量部署

## 偵測能力

- 身份冒用（帳號盜用、地理位移異常）
- 交易詐欺（高頻率攻擊、結構化拆分洗錢）
- 退款濫用（高退款率、退款環）
- 平台獎勵濫用（多帳號偵測）

## 技術棧

- **API**: FastAPI + Python 3.11
- **ML**: XGBoost + Isolation Forest + MLflow
- **串流**: Apache Kafka
- **資料庫**: PostgreSQL + Redis
- **容器**: Docker + Kubernetes (EKS)
- **IaC**: Terraform
- **CI/CD**: GitHub Actions
- **監控**: Prometheus + Grafana
