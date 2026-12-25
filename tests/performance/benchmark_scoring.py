"""Local latency & throughput benchmark for the real-time fraud scoring API.

Measures:
  - End-to-end HTTP scoring latency (mean, p50, p95, p99, max)
  - Server-reported internal component breakdown (feature fetch, XGBoost inference, rule engine)
  - Effective sequential throughput (transactions/sec)

Usage:
  python tests/performance/benchmark_scoring.py --url http://localhost:8000 --requests 200
"""

from __future__ import annotations

import argparse
import random
import statistics
import time
import uuid
from datetime import datetime, timezone

import httpx
import numpy as np


def run_benchmark(base_url: str, num_requests: int = 200, warmup: int = 15) -> dict:
    client = httpx.Client(base_url=base_url.rstrip("/"), timeout=10.0)
    cities = ["Mumbai", "Delhi", "Bengaluru", "Hyderabad", "Pune", "Dubai"]
    cats = ["grocery", "retail", "dining", "electronics", "travel", "crypto_exchange"]

    def make_tx(i: int) -> dict:
        return {
            "transaction_id": f"TXN-BENCH-{uuid.uuid4().hex[:10].upper()}",
            "user_id": f"USR-B-{i % 40:03d}",
            "amount": round(random.uniform(250, 45000), 2),
            "currency": "INR",
            "city": random.choice(cities),
            "device_id": f"DEV-B-{i % 40:03d}-A",
            "merchant_category": random.choice(cats),
            "payment_method": random.choice(["UPI", "CREDIT_CARD"]),
            "transaction_status": "SUCCESS",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    # Warm-up (excluded from metrics)
    for i in range(warmup):
        client.post("/api/v1/transactions/score", json=make_tx(i))

    e2e_ms: list[float] = []
    feat_ms: list[float] = []
    inf_ms: list[float] = []
    rule_ms: list[float] = []

    t_bench_start = time.perf_counter()
    for i in range(num_requests):
        tx = make_tx(i)
        t0 = time.perf_counter()
        resp = client.post("/api/v1/transactions/score", json=tx)
        elapsed = (time.perf_counter() - t0) * 1000.0
        resp.raise_for_status()
        body = resp.json()
        e2e_ms.append(elapsed)
        feat_ms.append(body["latency"]["feature_retrieval_ms"])
        inf_ms.append(body["latency"]["model_inference_ms"])
        rule_ms.append(body["latency"]["rule_engine_ms"])
    total_sec = time.perf_counter() - t_bench_start
    client.close()

    def stats(arr: list[float]) -> dict:
        a = np.asarray(arr, dtype=np.float64)
        return {
            "mean": round(float(np.mean(a)), 2),
            "p50": round(float(np.percentile(a, 50)), 2),
            "p95": round(float(np.percentile(a, 95)), 2),
            "p99": round(float(np.percentile(a, 99)), 2),
            "max": round(float(np.max(a)), 2),
        }

    report = {
        "requests": num_requests,
        "warmup": warmup,
        "total_time_sec": round(total_sec, 2),
        "sequential_tps": round(num_requests / max(total_sec, 1e-6), 2),
        "e2e_http_ms": stats(e2e_ms),
        "feature_retrieval_ms": stats(feat_ms),
        "model_inference_ms": stats(inf_ms),
        "rule_engine_ms": stats(rule_ms),
        "meets_p99_50ms_target": bool(np.percentile(e2e_ms, 99) < 50.0),
    }
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Benchmark Fraud Scoring API latency")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--warmup", type=int, default=15)
    args = parser.parse_args()

    rep = run_benchmark(args.url, args.requests, args.warmup)
    print("\n=== Fraud Scoring Local Benchmark Report ===")
    print(f"Requests:         {rep['requests']} (warmup {rep['warmup']})")
    print(f"Total duration:   {rep['total_time_sec']} s")
    print(f"Sequential TPS:   {rep['sequential_tps']} tx/sec")
    print(f"E2E HTTP Latency: avg={rep['e2e_http_ms']['mean']}ms p50={rep['e2e_http_ms']['p50']}ms p95={rep['e2e_http_ms']['p95']}ms p99={rep['e2e_http_ms']['p99']}ms max={rep['e2e_http_ms']['max']}ms")
    print(f"Feature Fetch:    avg={rep['feature_retrieval_ms']['mean']}ms p99={rep['feature_retrieval_ms']['p99']}ms")
    print(f"XGBoost Infer:    avg={rep['model_inference_ms']['mean']}ms p99={rep['model_inference_ms']['p99']}ms")
    print(f"Rule Engine:      avg={rep['rule_engine_ms']['mean']}ms p99={rep['rule_engine_ms']['p99']}ms")
    print(f"p99 < 50ms goal:  {'PASS' if rep['meets_p99_50ms_target'] else 'MISS'}")
