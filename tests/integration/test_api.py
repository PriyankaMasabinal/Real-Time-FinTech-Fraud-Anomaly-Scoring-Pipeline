"""Integration tests exercising FastAPI REST endpoints end-to-end with SQLite + InMemory store."""

from __future__ import annotations

import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client():
    tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp_db.close()
    os.environ["DATABASE_URL"] = f"sqlite:///{tmp_db.name}"
    os.environ["STREAM_BACKEND"] = "memory"
    os.environ["EMBED_STREAM_WORKER"] = "false"

    # Reset cached settings/engine so test DB is used cleanly
    from backend.app.config import get_settings
    from backend.app.database import session as db_session

    get_settings.cache_clear()
    db_session._engine = None
    db_session._SessionLocal = None

    from backend.app.main import create_app

    app = create_app()
    with TestClient(app) as tc:
        yield tc

    Path(tmp_db.name).unlink(missing_ok=True)


def test_health_and_model_metrics(client: TestClient):
    r_health = client.get("/api/v1/system/health")
    assert r_health.status_code == 200
    body = r_health.json()
    assert body["services"]["database"]["status"] == "healthy"
    assert body["services"]["model"]["status"] == "healthy"

    r_metrics = client.get("/api/v1/model/metrics")
    assert r_metrics.status_code == 200
    m = r_metrics.json()
    assert "selected_model" in m
    assert "model_comparison" in m
    assert m["metrics"]["pr_auc"] > 0.80


def test_score_list_investigate_override_and_duplicate_idempotency(client: TestClient):
    tx_payload = {
        "transaction_id": "TXN-INT-0001",
        "user_id": "USR-INT-01",
        "amount": 950.0,
        "currency": "INR",
        "city": "Mumbai",
        "device_id": "DEV-INT-A",
        "merchant_category": "grocery",
        "payment_method": "UPI",
        "transaction_status": "SUCCESS",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    r1 = client.post("/api/v1/transactions/score", json=tx_payload)
    assert r1.status_code == 200
    s1 = r1.json()
    assert s1["decision"] in ("APPROVE", "CHALLENGE", "BLOCK")
    assert s1["is_duplicate"] is False

    # Re-submitting exact same transaction_id must be idempotent
    r_dup = client.post("/api/v1/transactions/score", json=tx_payload)
    assert r_dup.status_code == 200
    assert r_dup.json()["is_duplicate"] is True

    # Score an obviously suspicious transaction for same user
    fraud_tx = {
        "transaction_id": "TXN-INT-0002",
        "user_id": "USR-INT-01",
        "amount": 125000.0,
        "currency": "INR",
        "city": "Dubai",
        "device_id": "DEV-ROGUE-999",
        "merchant_category": "crypto_exchange",
        "payment_method": "CREDIT_CARD",
        "transaction_status": "FAILED",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    r2 = client.post("/api/v1/transactions/score", json=fraud_tx)
    assert r2.status_code == 200
    s2 = r2.json()
    assert s2["decision"] in ("CHALLENGE", "BLOCK")

    # Dashboard summary reflects real stored rows
    r_sum = client.get("/api/v1/dashboard/summary")
    assert r_sum.status_code == 200
    assert r_sum.json()["kpis"]["total_transactions"] >= 2

    # Investigation detail returns full SHAP & user profile
    r_det = client.get("/api/v1/transactions/TXN-INT-0002")
    assert r_det.status_code == 200
    assert len(r_det.json()["transaction"]["contributing_features"]) > 0

    # User features endpoint
    r_feat = client.get("/api/v1/features/USR-INT-01")
    assert r_feat.status_code == 200
    assert r_feat.json()["tx_count_total"] >= 2

    # Analyst override creates audit trail
    r_ov = client.post(
        "/api/v1/transactions/TXN-INT-0002/override",
        json={"override_decision": "BLOCK", "notes": "Confirmed suspicious travel", "actor": "pytest"},
    )
    assert r_ov.status_code == 200
    r_audit = client.get("/api/v1/audit-logs")
    assert r_audit.status_code == 200
    assert any(a["event_type"] == "ANALYST_OVERRIDE" for a in r_audit.json()["items"])


def test_rules_and_thresholds_endpoints(client: TestClient):
    r_rules = client.get("/api/v1/rules")
    assert r_rules.status_code == 200
    assert len(r_rules.json()["items"]) >= 8

    r_th = client.put(
        "/api/v1/config/thresholds",
        json={"challenge_threshold": 0.38, "block_threshold": 0.72, "ml_weight": 0.65, "rule_weight": 0.35},
    )
    assert r_th.status_code == 200
    assert r_th.json()["block_threshold"] == 0.72
