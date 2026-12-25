# Local Setup Guide

## Option A — Full Docker Compose Stack (Recommended)

Starts PostgreSQL 16, Redis 7, Redpanda (Kafka-compatible), FastAPI backend (with embedded stream processor), and React/Nginx frontend.

```bash
cd fraud-detection-pipeline
cp .env.example .env

# Build and start core stack
docker compose -f infrastructure/docker-compose.yml up --build -d

# Optional: also start ClickHouse for analytical queries
docker compose -f infrastructure/docker-compose.yml --profile analytics up -d

# Check container health
docker compose -f infrastructure/docker-compose.yml ps
```

Open:
- Dashboard UI: `http://localhost:3000`
- FastAPI Swagger Docs: `http://localhost:8000/docs`
- System Health: `http://localhost:8000/api/v1/system/health`

## Option B — Local Development (Infra in Docker, Apps Local)

```bash
# 1. Start PostgreSQL, Redis, and Redpanda only
docker compose -f infrastructure/docker-compose.yml up -d postgres redis redpanda redpanda-init

# 2. Python environment & ML training
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
python ml/training/train_pipeline.py --events 20000 --smote

# 3. Start FastAPI backend
uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --reload

# 4. In another terminal, start the React dashboard
cd frontend
npm install
npm run dev
```

Open:
- Dashboard UI: `http://localhost:5173`
- API: `http://localhost:8000`

## Running Standalone CLI Transaction Simulator

```bash
# Emit continuously into Redpanda/Kafka
python simulator/transaction_generator.py --mode kafka --tps 5 --fraud-rate 0.08 --events 500

# Or emit directly over HTTP
python simulator/transaction_generator.py --mode http --tps 5 --fraud-rate 0.08 --events 100
```

## Running Tests & Benchmarks

```bash
# Unit + Integration tests
pytest tests/unit tests/integration -v

# Scoring latency benchmark
python tests/performance/benchmark_scoring.py --url http://127.0.0.1:8000 --requests 200
```
