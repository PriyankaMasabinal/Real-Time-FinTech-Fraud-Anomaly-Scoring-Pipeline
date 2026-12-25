# Architecture — SentinelPay Real-Time FinTech Fraud & Anomaly Scoring Pipeline

## High-Level Data Flow

```text
Transaction Simulator / Client Payment Gateway
                 │
                 ▼
      Redpanda / Apache Kafka
     Topic: transactions.raw (3 partitions)
                 │
                 ▼
     Python Stream Processor Worker
  (manual offset commit · bounded retries · DLQ)
                 │
                 ▼
    Real-Time Causal Feature Engineering
  (1m / 2m / 10m / 24h ZSETs · geo-velocity · z-score)
                 │
                 ▼
       Redis Online Feature Store
   (single-pipeline read/write · SETNX dedup)
                 │
        ┌────────┴────────┐
        ▼                 ▼
 XGBoost Native      Deterministic
  Booster Model       Rule Engine
 (TreeSHAP contribs) (configurable DB rules)
        └────────┬────────┘
                 ▼
        Hybrid Decision Engine
   APPROVE  |  CHALLENGE  |  BLOCK
                 │
        ┌────────┼────────┐
        ▼        ▼        ▼
  PostgreSQL  Kafka    WebSocket
   (ACID DB  (scored    Broadcast
   + Audit)   topic)    (/ws/transactions)
                 │
                 ▼
     React + TypeScript Dashboard
```

## Core Engineering Guarantees

### 1. Zero Training/Serving Skew & Zero Future Leakage
- Feature names and calculation logic live in [`ml/preprocessing/features.py`](../ml/preprocessing/features.py) and match the online Redis feature store ([`backend/app/features/store.py`](../backend/app/features/store.py)) bit-for-bit.
- During offline training, transactions are sorted strictly in `(timestamp, transaction_id)` ascending order and rolled causally (`t_prev < t_curr`).
- Train/test split is **temporal 75% / 25%** so the model is evaluated strictly on future unseen traffic. SMOTE and `StandardScaler` are fitted *only* inside the training fold.

### 2. Event-Time Ordering, Late Events & Idempotency
- Redis stores per-user rolling 24-hour events in a Sorted Set (`ZSET`) keyed by **event-time epoch milliseconds**.
- When an event arrives late (`now - event_ts > MAX_ALLOWED_LATENESS_SEC`), it is flagged `is_late_event=true` and scored strictly via `ZRANGEBYSCORE` up to `event_ts` (ignoring any newer events already in Redis).
- Every incoming `transaction_id` is guarded by Redis `SET tx:seen:{id} 1 NX EX <ttl>`. Duplicate replays never inflate rolling velocity windows or double-persist rows.

### 3. Dead-Letter Queue (DLQ) & Event Replay
- Malformed JSON or Pydantic schema violations route straight to `transactions.dlq` and PostgreSQL `dead_letter_events`.
- Transient processing errors are retried with exponential backoff (`KAFKA_MAX_RETRIES=3`). Offsets commit **only after** successful scoring or DLQ persistence — ensuring no silent event loss.
- Operators can replay pending DLQ events individually or in bulk via `POST /api/v1/dlq/replay`.

### 4. Hybrid Explainable Decisions
- No single deterministic rule can auto-block a low-ML-risk transaction.
- Combined risk score balances ML probability and weighted rule signals:
  `combined = w_ml * p_xgboost + w_rule * min(sum(triggered_weights), 1.0) (+0.08 corroboration boost if ML >= 0.50 and >=2 rules fire)`
- Every decision stores exact **TreeSHAP feature contributions** (`pred_contribs=True`), triggered rule payloads, and a plain-English explanation.

### 5. Migration Path to Apache Flink & ClickHouse
- **Apache Flink**: Replace `backend/app/streaming/processor.py` with a PyFlink / Flink SQL job consuming `transactions.raw` with watermarked sliding event-time windows (`TUMBLE` / `HOP`), writing updated state into Redis or calling FastAPI gRPC/REST scoring.
- **ClickHouse**: An optional `clickhouse` service profile is included in `infrastructure/docker-compose.yml` (`--profile analytics`). Connect a lightweight Kafka engine table in ClickHouse subscribing to `transactions.scored` for multi-billion-row OLAP aggregations while keeping PostgreSQL strictly for transactional ACID lookups.
