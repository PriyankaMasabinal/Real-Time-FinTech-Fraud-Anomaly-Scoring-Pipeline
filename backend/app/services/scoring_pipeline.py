"""End-to-end real-time fraud scoring pipeline orchestrator.

Execution flow per transaction:
  1. Idempotency check (Redis SETNX / dedup set)
  2. Real-time causal feature retrieval & rolling update (Redis ZSET + Hash)
  3. ML inference + exact TreeSHAP contributing features (XGBoost Booster)
  4. Configurable deterministic rule engine evaluation
  5. Hybrid Risk Decision Engine (APPROVE / CHALLENGE / BLOCK)
  6. PostgreSQL persistence (transactions + fraud_decisions + audit_logs)
  7. Telemetry update (actual latencies + TPS)
  8. Optional Kafka scored-topic publish & WebSocket broadcast
"""

from __future__ import annotations

import logging
import time
from typing import Any

from backend.app.config import Settings
from backend.app.database.models import (
    AuditLogRecord,
    FraudDecisionRecord,
    FraudRuleRecord,
    SystemConfigRecord,
    TransactionRecord,
)
from backend.app.database.session import session_scope
from backend.app.features.store import FeatureStoreProtocol
from backend.app.fraud_rules.engine import (
    DecisionThresholds,
    FraudRuleEngine,
    RuleConfig,
)
from backend.app.services.metrics_tracker import MetricsTracker
from backend.app.services.model_service import FraudModelService
from backend.app.services.ws_manager import WebSocketManager
from backend.app.streaming.kafka_client import KafkaBus
from ml.preprocessing.features import get_city_coords, parse_timestamp

logger = logging.getLogger(__name__)


class FraudScoringPipeline:
    def __init__(
        self,
        settings: Settings,
        feature_store: FeatureStoreProtocol,
        model_service: FraudModelService,
        rule_engine: FraudRuleEngine,
        metrics: MetricsTracker,
        ws_manager: WebSocketManager | None = None,
        kafka_bus: KafkaBus | None = None,
    ) -> None:
        self.settings = settings
        self.feature_store = feature_store
        self.model_service = model_service
        self.rule_engine = rule_engine
        self.metrics = metrics
        self.ws_manager = ws_manager
        self.kafka_bus = kafka_bus

        # Lightweight cached rules & thresholds refreshed every 5s or on update API call
        self._cached_rules: list[RuleConfig] = []
        self._cached_thresholds = DecisionThresholds(
            challenge_threshold=settings.challenge_threshold,
            block_threshold=settings.block_threshold,
            ml_weight=settings.ml_weight,
            rule_weight=settings.rule_weight,
        )
        self._config_loaded_at: float = 0.0

    def refresh_config(self, force: bool = False) -> tuple[list[RuleConfig], DecisionThresholds]:
        now = time.time()
        if not force and self._cached_rules and (now - self._config_loaded_at) < 5.0:
            return self._cached_rules, self._cached_thresholds

        try:
            with session_scope() as db:
                rule_rows = db.query(FraudRuleRecord).all()
                self._cached_rules = [
                    RuleConfig(
                        rule_id=r.rule_id,
                        name=r.name,
                        description=r.description,
                        category=r.category,
                        weight=r.weight,
                        threshold_value=r.threshold_value,
                        secondary_threshold=r.secondary_threshold,
                        enabled=r.enabled,
                    )
                    for r in rule_rows
                ]
                cfg = db.get(SystemConfigRecord, "thresholds")
                if cfg and isinstance(cfg.value, dict):
                    self._cached_thresholds = DecisionThresholds(
                        challenge_threshold=float(cfg.value.get("challenge_threshold", self.settings.challenge_threshold)),
                        block_threshold=float(cfg.value.get("block_threshold", self.settings.block_threshold)),
                        ml_weight=float(cfg.value.get("ml_weight", self.settings.ml_weight)),
                        rule_weight=float(cfg.value.get("rule_weight", self.settings.rule_weight)),
                    )
            self._config_loaded_at = now
        except Exception as exc:
            logger.warning("Failed to refresh rules/thresholds from DB: %s", exc)

        return self._cached_rules, self._cached_thresholds

    def score_transaction(
        self,
        tx_payload: dict[str, Any],
        source: str = "api",
        persist: bool = True,
        publish_scored: bool = True,
    ) -> dict[str, Any]:
        t_start = time.perf_counter()
        tx_id = str(tx_payload["transaction_id"])
        user_id = str(tx_payload["user_id"])
        amount = float(tx_payload["amount"])
        city = str(tx_payload["city"])
        lat, lon = get_city_coords(city, tx_payload.get("latitude"), tx_payload.get("longitude"))
        dt = parse_timestamp(tx_payload["timestamp"])
        currency = str(tx_payload.get("currency", "INR")).upper()
        payment_method = str(tx_payload.get("payment_method", "UPI")).upper()
        status = str(tx_payload.get("transaction_status", "SUCCESS")).upper()
        location = tx_payload.get("location") or f"{city}, India"
        is_fraud_sim = None
        if tx_payload.get("is_fraud") is not None:
            is_fraud_sim = bool(int(tx_payload["is_fraud"]))
        fraud_scenario = tx_payload.get("fraud_scenario")

        # 1. Idempotency check
        is_dup = self.feature_store.check_and_mark_duplicate(tx_id)
        if is_dup:
            self.metrics.record_duplicate()
            if persist:
                existing = self._load_existing_decision(tx_id)
                if existing is not None:
                    existing["is_duplicate"] = True
                    return existing
            # Fallback structured duplicate response
            total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
            return {
                "transaction_id": tx_id,
                "user_id": user_id,
                "amount": amount,
                "currency": currency,
                "city": city,
                "payment_method": payment_method,
                "timestamp": dt.isoformat(),
                "fraud_probability": 0.0,
                "rule_risk_score": 0.0,
                "combined_risk_score": 0.0,
                "risk_level": "LOW",
                "decision": "APPROVE",
                "triggered_rules": [],
                "contributing_features": [],
                "decision_explanation": "Duplicate transaction_id detected; skipped re-scoring for idempotency.",
                "model_version": self.model_service.version,
                "is_duplicate": True,
                "is_late_event": False,
                "is_fraud_simulated": is_fraud_sim,
                "fraud_scenario": fraud_scenario,
                "latency": {
                    "feature_retrieval_ms": 0.0,
                    "model_inference_ms": 0.0,
                    "rule_engine_ms": 0.0,
                    "total_latency_ms": total_ms,
                },
            }

        # 2. Online Feature Retrieval & Update (Redis ZSET + Hash)
        t_feat = time.perf_counter()
        normalized_tx = {
            **tx_payload,
            "latitude": lat,
            "longitude": lon,
            "timestamp": dt.isoformat(),
            "payment_method": payment_method,
            "transaction_status": status,
        }
        features, is_late = self.feature_store.compute_and_update(
            normalized_tx,
            max_lateness_sec=self.settings.max_allowed_lateness_sec,
        )
        feature_ms = round((time.perf_counter() - t_feat) * 1000.0, 3)

        # 3. ML Inference + TreeSHAP Feature Contributions
        fraud_prob, contributing_features, inference_ms = self.model_service.predict_with_explanation(features)

        # 4. Configurable Rule Engine + Hybrid Decision
        t_rule = time.perf_counter()
        rules, thresholds = self.refresh_config()
        rule_risk_score, triggered_rules = self.rule_engine.evaluate_rules(features, rules)
        decision_info = self.rule_engine.combine_decision(
            ml_probability=fraud_prob,
            rule_risk_score=rule_risk_score,
            triggered_rules=triggered_rules,
            thresholds=thresholds,
        )
        rule_ms = round((time.perf_counter() - t_rule) * 1000.0, 3)

        # Measure scoring-only latency before heavy optional fanout
        total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)

        # 5. Persist Transaction, Decision & Audit Log to PostgreSQL
        if persist:
            with session_scope() as db:
                tx_row = TransactionRecord(
                    transaction_id=tx_id,
                    user_id=user_id,
                    amount=amount,
                    currency=currency,
                    transaction_type=str(tx_payload.get("transaction_type", "P2M")),
                    merchant_id=str(tx_payload.get("merchant_id", "MER-001")),
                    merchant_category=str(tx_payload.get("merchant_category", "retail")),
                    location=location,
                    city=city,
                    latitude=lat,
                    longitude=lon,
                    device_id=str(tx_payload["device_id"]),
                    ip_address=str(tx_payload.get("ip_address", "0.0.0.0")),
                    timestamp=dt,
                    payment_method=payment_method,
                    transaction_status=status,
                    is_fraud_simulated=is_fraud_sim,
                    fraud_scenario=fraud_scenario,
                    is_late_event=is_late,
                )
                db.add(tx_row)
                db.flush()

                dec_row = FraudDecisionRecord(
                    transaction_id=tx_id,
                    fraud_probability=fraud_prob,
                    rule_risk_score=rule_risk_score,
                    combined_risk_score=decision_info["combined_risk_score"],
                    risk_level=decision_info["risk_level"],
                    decision=decision_info["decision"],
                    triggered_rules=triggered_rules,
                    contributing_features=contributing_features,
                    feature_snapshot=features,
                    decision_explanation=decision_info["decision_explanation"],
                    model_version=self.model_service.version,
                    feature_retrieval_ms=feature_ms,
                    model_inference_ms=inference_ms,
                    rule_engine_ms=rule_ms,
                    total_latency_ms=total_ms,
                )
                db.add(dec_row)

                if decision_info["decision"] in ("CHALLENGE", "BLOCK") or is_late:
                    severity = "CRITICAL" if decision_info["decision"] == "BLOCK" else "WARNING"
                    db.add(
                        AuditLogRecord(
                            event_type=f"DECISION_{decision_info['decision']}",
                            entity_id=tx_id,
                            actor=source,
                            severity=severity,
                            details={
                                "user_id": user_id,
                                "amount": amount,
                                "city": city,
                                "combined_score": decision_info["combined_risk_score"],
                                "ml_probability": fraud_prob,
                                "rules_triggered": [r["rule_id"] for r in triggered_rules],
                                "is_late_event": is_late,
                            },
                        )
                    )

            total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)

        result = {
            "transaction_id": tx_id,
            "user_id": user_id,
            "amount": amount,
            "currency": currency,
            "city": city,
            "location": location,
            "merchant_category": str(tx_payload.get("merchant_category", "retail")),
            "payment_method": payment_method,
            "transaction_status": status,
            "timestamp": dt.isoformat(),
            "fraud_probability": fraud_prob,
            "rule_risk_score": rule_risk_score,
            "combined_risk_score": decision_info["combined_risk_score"],
            "risk_level": decision_info["risk_level"],
            "decision": decision_info["decision"],
            "triggered_rules": triggered_rules,
            "contributing_features": contributing_features,
            "decision_explanation": decision_info["decision_explanation"],
            "model_version": self.model_service.version,
            "is_duplicate": False,
            "is_late_event": is_late,
            "is_fraud_simulated": is_fraud_sim,
            "fraud_scenario": fraud_scenario,
            "latency": {
                "feature_retrieval_ms": feature_ms,
                "model_inference_ms": inference_ms,
                "rule_engine_ms": rule_ms,
                "total_latency_ms": total_ms,
            },
        }

        self.metrics.record_scored(
            total_ms=total_ms,
            feature_ms=feature_ms,
            inference_ms=inference_ms,
            rule_ms=rule_ms,
            is_late=is_late,
        )

        # 6. Publish scored event to Kafka scored topic (if connected)
        if publish_scored and self.kafka_bus is not None:
            ok = self.kafka_bus.publish(self.settings.kafka_topic_scored, user_id, result)
            if ok:
                self.metrics.record_kafka_produced(1)

        # 7. Push live update to connected dashboard WebSocket clients
        if self.ws_manager is not None:
            self.ws_manager.broadcast_threadsafe({"type": "transaction", "data": result})

        return result

    def _load_existing_decision(self, tx_id: str) -> dict[str, Any] | None:
        try:
            with session_scope() as db:
                tx = db.query(TransactionRecord).filter(TransactionRecord.transaction_id == tx_id).first()
                if not tx or not tx.decision:
                    return None
                d = tx.decision
                return {
                    "transaction_id": tx.transaction_id,
                    "user_id": tx.user_id,
                    "amount": tx.amount,
                    "currency": tx.currency,
                    "city": tx.city,
                    "payment_method": tx.payment_method,
                    "timestamp": tx.timestamp.isoformat(),
                    "fraud_probability": d.fraud_probability,
                    "rule_risk_score": d.rule_risk_score,
                    "combined_risk_score": d.combined_risk_score,
                    "risk_level": d.risk_level,
                    "decision": d.decision,
                    "triggered_rules": d.triggered_rules,
                    "contributing_features": d.contributing_features,
                    "decision_explanation": d.decision_explanation,
                    "model_version": d.model_version,
                    "is_duplicate": True,
                    "is_late_event": tx.is_late_event,
                    "is_fraud_simulated": tx.is_fraud_simulated,
                    "fraud_scenario": tx.fraud_scenario,
                    "latency": {
                        "feature_retrieval_ms": d.feature_retrieval_ms,
                        "model_inference_ms": d.model_inference_ms,
                        "rule_engine_ms": d.rule_engine_ms,
                        "total_latency_ms": d.total_latency_ms,
                    },
                }
        except Exception:
            return None
