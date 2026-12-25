# SentinelPay — Real-Time FinTech Fraud & Anomaly Scoring Pipeline

A production-inspired, end-to-end **real-time UPI and card payment fraud detection platform** combining **Redpanda/Kafka streaming**, **Redis online behavioral features**, **XGBoost + TreeSHAP explainable inference**, a **configurable deterministic rule engine**, **PostgreSQL persistence**, **WebSocket live streaming**, and a **6-page React + TypeScript monitoring dashboard**.

---

## Problem Statement & Objectives

Modern instant payment rails (UPI, credit/debit cards) require fraud scoring in **tens of milliseconds** without sacrificing recall on rare, evolving attack patterns (impossible travel, rapid velocity bursts, repeated failed probes, unrecognized devices, night-time spending spikes).

Every incoming transaction is evaluated in real time and routed to:
- **APPROVE** — Low combined risk; matches user historical baseline.
- **CHALLENGE** — Medium/elevated risk; trigger step-up OTP / biometric verification.
- **BLOCK** — High/critical risk; block immediately and log full audit trail.

---

## Architecture

```text
Transaction Simulator / REST Scoring API
                 │
                 ▼
      Redpanda / Apache Kafka
  (transactions.raw · scored · dlq)
                 │
                 ▼
     Python Stream Processor Worker
 (manual offset commit · retry · DLQ)
                 │
                 ▼
   Causal Online Feature Engineering
 (1m/2m/10m/24h windows · geo-velocity)
                 │
                 ▼
      Redis Online Feature Store
 (ZSET event-time · Hash stats · SETNX dedup)
                 │
        ┌────────┴────────┐
        ▼                 ▼
 XGBoost Native      Configurable
  Booster Model       Rule Engine
 (TreeSHAP contribs) (PostgreSQL rules)
        └────────┬────────┘
                 ▼
     Hybrid Risk Decision Engine
   APPROVE  |  CHALLENGE  |  BLOCK
                 │
        ┌────────┼────────┐
        ▼        ▼        ▼
  PostgreSQL   Kafka    WebSocket
  (ACID +     (scored   (/ws/transactions)
   Audit)      topic)
                 │
                 ▼
   React + TypeScript + Recharts UI
```

See [docs/architecture.md](docs/architecture.md) for event-time late-event handling, DLQ replay semantics, and migration paths to Apache Flink and ClickHouse.

---

## Technology Stack

| Layer | Technology |
| --- | --- |
| **Frontend** | React 18, TypeScript, Tailwind CSS, Recharts, Lucide Icons, Vite |
| **Backend** | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0, WebSockets |
| **Machine Learning** | Pandas, NumPy, Scikit-learn, XGBoost (native Booster + TreeSHAP), imbalanced-learn (SMOTE), Joblib |
| **Streaming** | Redpanda (Kafka-compatible v24.3.6), `confluent-kafka` Python worker |
| **Online Features** | Redis 7 (Sorted Sets + Hashes + TTL + `SETNX` idempotency) |
| **Database** | PostgreSQL 16 (transactions, decisions, rules, audit logs, DLQ, model runs); optional ClickHouse profile |
| **Infrastructure** | Docker, Docker Compose, Nginx reverse proxy |

---

## Project Structure

```text
fraud-detection-pipeline/
├── frontend/                  # React + TypeScript + Tailwind + Recharts dashboard
│   └── src/{components,pages,charts,services,hooks,types}/
├── backend/                   # FastAPI service, DB models, Redis store, rules, Kafka worker
│   └── app/{api,models,services,schemas,database,streaming,features,fraud_rules}/
├── ml/                        # Causal feature module, EDA guide, training, saved models
│   ├── data/
│   ├── notebooks/
│   ├── preprocessing/features.py
│   ├── training/train_pipeline.py
│   ├── evaluation/evaluator.py
│   └── saved_models/
├── simulator/                 # Synthetic UPI/card generator (7 fraud scenarios)
│   └── transaction_generator.py
├── infrastructure/            # Docker Compose, Redis config, Kafka topic spec
├── tests/                     # Unit, integration, and local latency benchmark suites
├── docs/                      # Architecture, API docs, and setup guide
├── .env.example
└── README.md
```

---

## Quick Start

### Option 1: Full Stack with Docker Compose

```bash
cp .env.example .env
docker compose -f infrastructure/docker-compose.yml up --build -d
```

Open:
- **Dashboard:** `http://localhost:3000`
- **Swagger API Docs:** `http://localhost:8000/docs`
- **System Health:** `http://localhost:8000/api/v1/system/health`

*(Optional ClickHouse profile: `docker compose -f infrastructure/docker-compose.yml --profile analytics up -d`)*

### Option 2: Hybrid Local Dev (Infra in Docker, Apps Local)

```bash
# 1. Start PostgreSQL, Redis, and Redpanda
docker compose -f infrastructure/docker-compose.yml up -d postgres redis redpanda redpanda-init

# 2. Install Python deps & train ML models
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp .env.example .env
python ml/training/train_pipeline.py --events 20000 --smote

# 3. Start FastAPI backend (includes embedded Redpanda stream worker)
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload

# 4. In another terminal, start the React dashboard
cd frontend && npm install && npm run dev
```

Open `http://localhost:5173`.

---

## Dataset & Machine Learning Pipeline

The synthetic transaction generator (`simulator/transaction_generator.py`) creates realistic UPI, credit card, and debit card events across **18 cities** (15 Indian metros + Dubai, Singapore, London) with user spending personas and **7 fraud scenarios**:

1. High-frequency rapid bursts
2. Multi-city impossible travel
3. Unusual high-amount spikes
4. Repeated failed payment probes
5. Escalating abnormal spending
6. Suspicious device changes
7. Unusual late-night transactions

**Model Training & Leakage Prevention:**
- Features are computed strictly causally in ascending `(timestamp, transaction_id)` order (zero future information).
- **Temporal 75% / 25% split** — trained on oldest transactions, evaluated on newest unseen transactions.
- **SMOTE** and scalers are fitted strictly inside the training fold.
- You can also upload a labeled CSV directly via the **Model Performance** dashboard page (`POST /api/v1/model/upload-train`).

### Measured Offline Test Metrics (20,000 events, temporal 75/25 split, SMOTE)

| Model | PR-AUC | ROC-AUC | Recall | Precision | F1-Score |
| --- | :---: | :---: | :---: | :---: | :---: |
| Logistic Regression | 0.9395 | 0.9873 | 0.9284 | 0.6765 | 0.7827 |
| Random Forest | 0.9667 | 0.9943 | 0.9165 | 0.9035 | 0.9100 |
| **XGBoost (Selected)** | **0.9718** | **0.9957** | **0.9332** | **0.8866** | **0.9093** |

*(Note: Metrics above reflect synthetic benchmark data generated by `simulator/transaction_generator.py`, where realistic merchant and spending overlap was intentionally introduced.)*

---

## API Overview & Sample Request

Full endpoint catalog: [docs/api_documentation.md](docs/api_documentation.md).

```bash
curl -X POST http://localhost:8000/api/v1/transactions/score \
  -H "Content-Type: application/json" \
  -d '{
    "transaction_id": "TXN-DEMO-1001",
    "user_id": "USR-BEHAV-99",
    "amount": 115000.0,
    "currency": "INR",
    "city": "Dubai",
    "device_id": "DEV-ROGUE-999",
    "merchant_category": "crypto_exchange",
    "payment_method": "CREDIT_CARD",
    "transaction_status": "FAILED",
    "timestamp": "2026-12-24T10:01:20+00:00"
  }'
```

---

## Testing & Performance Benchmark

```bash
# Run unit + API integration tests
pytest tests/unit tests/integration -v

# Run local latency benchmark against live stack
python tests/performance/benchmark_scoring.py --url http://127.0.0.1:8000 --requests 200 --warmup 20
```

### Verified Local Benchmark Results

Executed locally against **real PostgreSQL 16 + real Redis 7 + real Redpanda v24.3.6 + native XGBoost Booster + TreeSHAP** (`200` measured requests after `20` warm-up requests):

| Metric | Measured Value |
| --- | :---: |
| Sequential Throughput | **50.49 tx/sec** |
| End-to-End HTTP Latency (avg) | **19.63 ms** |
| End-to-End HTTP Latency (p50) | **19.26 ms** |
| End-to-End HTTP Latency (p95) | **22.76 ms** |
| End-to-End HTTP Latency (p99) | **24.98 ms** (`< 50 ms` target: **PASS**) |
| End-to-End HTTP Latency (max) | **26.20 ms** |
| Redis Online Feature Fetch (avg / p99) | **1.87 ms / 2.80 ms** |
| XGBoost Inference + TreeSHAP (avg / p99) | **3.77 ms / 5.64 ms** |
| Deterministic Rule Engine (avg / p99) | **0.05 ms / 0.17 ms** |

*Benchmark excludes external internet latency and represents single-client sequential HTTP scoring.*

---

## Dashboard Pages

1. **Overview Dashboard** — Real-time KPIs, volume & suspicious trend area chart, decision donut, fraud trends by city, and INR amount histogram.
2. **Live Transaction Monitor** — WebSocket-driven table with Pause/Resume, multi-criteria filtering, and custom **Score Test Tx** modal.
3. **Fraud Alerts** — Actionable CHALLENGE/BLOCK queue showing simulated vs predicted labels, triggered rules, recommended actions, and analyst overrides.
4. **Transaction Investigation** — Deep dossier with TreeSHAP feature contribution bar chart, risk decomposition, user spending baseline, device/network context, geo trail, and activity timeline.
5. **Model Performance** — Model comparison chart, confusion matrix, ROC & PR curves, feature importances, live decision threshold sliders, and CSV upload + retraining.
6. **System Health** — Live PostgreSQL, Redis, Redpanda, and worker status, measured latency percentiles, DLQ inspector with **Replay Pending Events**, live rule editor, and audit logs.

---

## Future Enhancements

- PyFlink / Flink SQL watermarked stream processing job replacing the Python worker for horizontal cluster scale.
- ClickHouse Kafka engine ingestion pipeline for multi-year analytical queries.
- Automated drift detection (PSI / feature distribution monitoring) and shadow model A/B evaluation.
- Role-based access control (RBAC) and mTLS between payment gateways and scoring nodes.
