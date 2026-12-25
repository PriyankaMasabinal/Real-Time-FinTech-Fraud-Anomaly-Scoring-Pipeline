"""Unit tests for causal feature engineering, Redis-mirror store, and fraud rule engine."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from backend.app.database.session import DEFAULT_FRAUD_RULES
from backend.app.features.store import InMemoryFeatureStore
from backend.app.fraud_rules.engine import DecisionThresholds, FraudRuleEngine, RuleConfig
from ml.preprocessing.features import FEATURE_COLUMNS, build_causal_features_batch, haversine_km


def _rules() -> list[RuleConfig]:
    return [RuleConfig(**r) for r in DEFAULT_FRAUD_RULES]


def test_haversine_distance_mumbai_delhi():
    dist = haversine_km(19.0760, 72.8777, 28.6139, 77.2090)
    assert 1130.0 <= dist <= 1170.0


def test_causal_features_no_future_leakage():
    t0 = datetime(2026, 12, 20, 10, 0, 0, tzinfo=timezone.utc)
    records = [
        {
            "transaction_id": "TX-1",
            "user_id": "U-1",
            "amount": 500.0,
            "city": "Mumbai",
            "device_id": "D-1",
            "timestamp": t0.isoformat(),
            "payment_method": "UPI",
            "transaction_status": "SUCCESS",
            "merchant_category": "grocery",
        },
        {
            "transaction_id": "TX-2",
            "user_id": "U-1",
            "amount": 50000.0,
            "city": "Dubai",
            "device_id": "D-2",
            "timestamp": (t0 + timedelta(seconds=60)).isoformat(),
            "payment_method": "CREDIT_CARD",
            "transaction_status": "SUCCESS",
            "merchant_category": "crypto_exchange",
        },
    ]
    feats, ordered = build_causal_features_batch(records)
    assert ordered[0]["transaction_id"] == "TX-1"
    # First transaction must NOT see TX-2's massive amount or Dubai city
    assert feats[0]["is_first_tx"] == 1.0
    assert feats[0]["tx_count_1m"] == 0.0
    assert feats[0]["avg_amount_hist"] == 500.0
    # Second transaction sees TX-1 strictly in its prior history
    assert feats[1]["is_first_tx"] == 0.0
    assert feats[1]["tx_count_1m"] == 1.0
    assert feats[1]["avg_amount_hist"] == 500.0
    assert feats[1]["amount_deviation_ratio"] == pytest.approx(100.0, abs=0.1)
    assert feats[1]["is_new_device"] == 1.0
    assert feats[1]["geo_distance_km"] > 1800.0
    for col in FEATURE_COLUMNS:
        assert col in feats[0]


def test_in_memory_feature_store_idempotency_and_late_events():
    store = InMemoryFeatureStore()
    now = datetime.now(timezone.utc)
    assert store.check_and_mark_duplicate("TX-DUP-1") is False
    assert store.check_and_mark_duplicate("TX-DUP-1") is True

    tx_now = {
        "transaction_id": "TX-NOW",
        "user_id": "U-9",
        "amount": 1000.0,
        "city": "Mumbai",
        "device_id": "DEV-A",
        "timestamp": now.isoformat(),
        "payment_method": "UPI",
        "transaction_status": "SUCCESS",
        "merchant_category": "grocery",
    }
    _, is_late_now = store.compute_and_update(tx_now, max_lateness_sec=300)
    assert is_late_now is False

    tx_late = {
        **tx_now,
        "transaction_id": "TX-LATE",
        "timestamp": (now - timedelta(minutes=15)).isoformat(),
    }
    late_feats, is_late = store.compute_and_update(tx_late, max_lateness_sec=300)
    assert is_late is True
    # Late event must NOT see the future tx_now in its 1m/10m window
    assert late_feats["tx_count_1m"] == 0.0


def test_rule_engine_single_rule_does_not_auto_block():
    engine = FraudRuleEngine()
    rules = _rules()
    thresholds = DecisionThresholds(challenge_threshold=0.40, block_threshold=0.75, ml_weight=0.65, rule_weight=0.35)
    features = {
        "tx_count_1m": 0.0,
        "tx_count_2m": 0.0,
        "unique_cities_2m": 1.0,
        "geo_velocity_kmh": 0.0,
        "geo_distance_km": 0.0,
        "amount": 90000.0,
        "amount_deviation_ratio": 1.5,
        "is_first_tx": 0.0,
        "failed_count_10m": 0.0,
        "is_new_device": 0.0,
        "is_night_tx": 0.0,
        "merchant_risk_score": 0.2,
        "is_new_city": 0.0,
    }
    rule_score, triggered = engine.evaluate_rules(features, rules)
    assert len(triggered) == 1
    assert triggered[0]["rule_id"] == "VERY_HIGH_AMOUNT"
    decision = engine.combine_decision(ml_probability=0.12, rule_risk_score=rule_score, triggered_rules=triggered, thresholds=thresholds)
    assert decision["decision"] != "BLOCK"


def test_rule_engine_corroborated_fraud_blocks():
    engine = FraudRuleEngine()
    rules = _rules()
    thresholds = DecisionThresholds()
    features = {
        "tx_count_1m": 4.0,
        "tx_count_2m": 6.0,
        "unique_cities_2m": 3.0,
        "geo_velocity_kmh": 2500.0,
        "geo_distance_km": 1150.0,
        "amount": 85000.0,
        "amount_deviation_ratio": 18.0,
        "is_first_tx": 0.0,
        "failed_count_10m": 4.0,
        "is_new_device": 1.0,
        "is_night_tx": 1.0,
        "hour_of_day": 2.0,
        "merchant_risk_score": 0.85,
        "is_new_city": 1.0,
    }
    rule_score, triggered = engine.evaluate_rules(features, rules)
    assert len(triggered) >= 6
    assert rule_score == 1.0
    decision = engine.combine_decision(ml_probability=0.92, rule_risk_score=rule_score, triggered_rules=triggered, thresholds=thresholds)
    assert decision["decision"] == "BLOCK"
    assert decision["risk_level"] == "CRITICAL"
