# API Documentation — SentinelPay Fraud Scoring Service

Base URL: `http://localhost:8000`
Interactive OpenAPI Docs: `http://localhost:8000/docs`

## Core Scoring & Transaction Endpoints

| Method | Endpoint | Description |
| --- | --- | --- |
| `POST` | `/api/v1/transactions/score` | Score a single transaction in real time with Redis + XGBoost + Rule Engine. |
| `GET` | `/api/v1/transactions` | Paginated transaction history with filters (`decision`, `risk_level`, `city`, `payment_method`, `search`, `start_date`, `end_date`). |
| `GET` | `/api/v1/transactions/{transaction_id}` | Full investigation dossier including TreeSHAP contributions, user baseline, geo trail, and recent activity. |
| `POST` | `/api/v1/transactions/{transaction_id}/override` | Analyst override (`APPROVE`/`CHALLENGE`/`BLOCK`) with immutable audit log entry. |
| `GET` | `/api/v1/features/{user_id}` | Fetch live online rolling behavioral features from Redis for a user. |

## Monitoring, Alerts & Dashboard Endpoints

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/v1/dashboard/summary` | Real SQL-aggregated KPIs, volume time-series, decision donut, fraud by city, amount histogram. |
| `GET` | `/api/v1/fraud/alerts` | Suspicious (`CHALLENGE` & `BLOCK`) transaction alerts with recommended actions. |
| `GET` | `/api/v1/system/health` | Live DB, Redis, Kafka/Redpanda, model, worker heartbeat, latency percentiles, and DLQ counts. |
| `GET` | `/api/v1/audit-logs` | Recent system, override, rule-change, retraining, and DLQ audit trail entries. |

## ML, Rules, Thresholds, DLQ & Simulator Controls

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/v1/model/metrics` | Active champion metrics, Logistic Regression / RF / XGBoost comparison, ROC/PR curves, EDA, feature importance. |
| `POST` | `/api/v1/model/upload-train` | Upload labeled CSV (`multipart/form-data`), retrain all 3 models, persist best model, and hot-reload. |
| `GET` | `/api/v1/rules` | List configurable fraud rules. |
| `PUT` | `/api/v1/rules/{rule_id}` | Update rule `weight`, `threshold_value`, `secondary_threshold`, or `enabled` live. |
| `GET` | `/api/v1/config/thresholds` | Retrieve active decision thresholds & ML/rule blending weights. |
| `PUT` | `/api/v1/config/thresholds` | Update decision thresholds live. |
| `GET` | `/api/v1/dlq` | Inspect Dead-Letter Queue events. |
| `POST` | `/api/v1/dlq/replay` | Replay selected `event_ids` or `replay_all_pending: true`. |
| `POST` | `/api/v1/simulator/start` | Start continuous transaction simulation (`tps`, `fraud_rate`, optional `scenario`). |
| `POST` | `/api/v1/simulator/stop` | Stop running transaction simulation. |
| `GET` | `/api/v1/simulator/status` | Retrieve current simulator status and emitted count. |

## WebSocket Endpoint

- `WS /ws/transactions` — Pushes live JSON frames:
  - `{"type": "connected", "data": {"metrics": ..., "simulator": ...}}`
  - `{"type": "transaction", "data": { ...ScoreResponse }}`
  - `{"type": "telemetry", "data": {"metrics": ..., "simulator": ...}}`

## Sample Scoring Request

```bash
curl -X POST http://localhost:8000/api/v1/transactions/score \
  -H "Content-Type: application/json" \
  -d '{
    "transaction_id": "TXN-DEMO-1001",
    "user_id": "USR-00042",
    "amount": 68500.00,
    "currency": "INR",
    "transaction_type": "TRANSFER",
    "merchant_id": "MER-CRY-404",
    "merchant_category": "crypto_exchange",
    "city": "Dubai",
    "device_id": "DEV-ROGUE-9911",
    "ip_address": "185.22.14.9",
    "payment_method": "UPI",
    "transaction_status": "SUCCESS"
  }'
```
