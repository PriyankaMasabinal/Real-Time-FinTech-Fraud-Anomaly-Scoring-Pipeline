"""FastAPI REST & WebSocket API routes for the Real-Time Fraud Scoring Pipeline."""

from __future__ import annotations

import logging
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from sqlalchemy import case, desc, func
from sqlalchemy.orm import Session

from backend.app.database.models import (
    AuditLogRecord,
    DeadLetterEventRecord,
    FraudDecisionRecord,
    FraudRuleRecord,
    ModelRunRecord,
    SystemConfigRecord,
    TransactionRecord,
)
from backend.app.database.session import check_db_health, get_db, session_scope
from backend.app.schemas.transaction import (
    AnalystOverrideRequest,
    DLQReplayRequest,
    RuleUpdateRequest,
    SimulatorStartRequest,
    ThresholdUpdateRequest,
    TransactionInput,
)
from ml.training.train_pipeline import train_and_evaluate

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1")


def _serialize_tx_summary(tx: TransactionRecord, dec: FraudDecisionRecord) -> dict[str, Any]:
    return {
        "transaction_id": tx.transaction_id,
        "user_id": tx.user_id,
        "amount": tx.amount,
        "currency": tx.currency,
        "transaction_type": tx.transaction_type,
        "merchant_id": tx.merchant_id,
        "merchant_category": tx.merchant_category,
        "location": tx.location,
        "city": tx.city,
        "device_id": tx.device_id,
        "ip_address": tx.ip_address,
        "timestamp": tx.timestamp.isoformat(),
        "payment_method": tx.payment_method,
        "transaction_status": tx.transaction_status,
        "is_fraud_simulated": tx.is_fraud_simulated,
        "fraud_scenario": tx.fraud_scenario,
        "is_late_event": tx.is_late_event,
        "fraud_probability": dec.fraud_probability,
        "rule_risk_score": dec.rule_risk_score,
        "combined_risk_score": dec.combined_risk_score,
        "risk_level": dec.risk_level,
        "decision": dec.decision,
        "analyst_override": dec.analyst_override,
        "analyst_notes": dec.analyst_notes,
        "triggered_rules": dec.triggered_rules,
        "decision_explanation": dec.decision_explanation,
        "model_version": dec.model_version,
        "latency": {
            "feature_retrieval_ms": dec.feature_retrieval_ms,
            "model_inference_ms": dec.model_inference_ms,
            "rule_engine_ms": dec.rule_engine_ms,
            "total_latency_ms": dec.total_latency_ms,
        },
    }


@router.post("/transactions/score")
def score_transaction(payload: TransactionInput, request: Request) -> dict[str, Any]:
    """Score an incoming transaction synchronously in real time and return explainable risk decision."""
    pipeline = request.app.state.pipeline
    try:
        result = pipeline.score_transaction(
            payload.model_dump(mode="python"),
            source="rest-api",
            persist=True,
            publish_scored=True,
        )
        return result
    except Exception as exc:
        logger.exception("Error scoring transaction %s", payload.transaction_id)
        request.app.state.metrics.record_failure()
        raise HTTPException(status_code=500, detail=f"Scoring failed: {exc}") from exc


@router.get("/transactions")
def list_transactions(
    decision: str | None = Query(default=None),
    risk_level: str | None = Query(default=None),
    city: str | None = Query(default=None),
    payment_method: str | None = Query(default=None),
    user_id: str | None = Query(default=None),
    search: str | None = Query(default=None),
    start_date: str | None = Query(default=None),
    end_date: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retrieve paginated transaction history with rich filters."""
    q = db.query(TransactionRecord, FraudDecisionRecord).join(
        FraudDecisionRecord,
        TransactionRecord.transaction_id == FraudDecisionRecord.transaction_id,
    )

    if decision:
        q = q.filter(FraudDecisionRecord.decision == decision.upper())
    if risk_level:
        q = q.filter(FraudDecisionRecord.risk_level == risk_level.upper())
    if city:
        q = q.filter(TransactionRecord.city.ilike(f"%{city}%"))
    if payment_method:
        q = q.filter(TransactionRecord.payment_method == payment_method.upper())
    if user_id:
        q = q.filter(TransactionRecord.user_id == user_id)
    if search:
        pattern = f"%{search.strip()}%"
        q = q.filter(
            (TransactionRecord.transaction_id.ilike(pattern))
            | (TransactionRecord.user_id.ilike(pattern))
            | (TransactionRecord.city.ilike(pattern))
            | (TransactionRecord.device_id.ilike(pattern))
        )
    if start_date:
        try:
            sd = datetime.fromisoformat(start_date.replace("Z", "+00:00"))
            q = q.filter(TransactionRecord.timestamp >= sd)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid start_date ISO format")
    if end_date:
        try:
            ed = datetime.fromisoformat(end_date.replace("Z", "+00:00"))
            q = q.filter(TransactionRecord.timestamp <= ed)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid end_date ISO format")

    total = q.count()
    rows = (
        q.order_by(desc(TransactionRecord.timestamp), desc(TransactionRecord.id))
        .offset((page - 1) * limit)
        .limit(limit)
        .all()
    )

    return {
        "total": total,
        "page": page,
        "limit": limit,
        "items": [_serialize_tx_summary(tx, dec) for tx, dec in rows],
    }


@router.get("/transactions/{transaction_id}")
def get_transaction_detail(
    transaction_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return full investigation view for a single transaction including user history & geo trail."""
    row = (
        db.query(TransactionRecord, FraudDecisionRecord)
        .join(FraudDecisionRecord, TransactionRecord.transaction_id == FraudDecisionRecord.transaction_id)
        .filter(TransactionRecord.transaction_id == transaction_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail=f"Transaction {transaction_id} not found")

    tx, dec = row
    data = _serialize_tx_summary(tx, dec)
    data["contributing_features"] = dec.contributing_features
    data["feature_snapshot"] = dec.feature_snapshot
    data["latitude"] = tx.latitude
    data["longitude"] = tx.longitude

    # Recent user activity & historical baseline directly from DB
    recent_rows = (
        db.query(TransactionRecord, FraudDecisionRecord)
        .join(FraudDecisionRecord, TransactionRecord.transaction_id == FraudDecisionRecord.transaction_id)
        .filter(TransactionRecord.user_id == tx.user_id)
        .order_by(desc(TransactionRecord.timestamp))
        .limit(20)
        .all()
    )
    recent_activity = [_serialize_tx_summary(r_tx, r_dec) for r_tx, r_dec in recent_rows]

    user_stats = (
        db.query(
            func.count(TransactionRecord.id),
            func.avg(TransactionRecord.amount),
            func.max(TransactionRecord.amount),
            func.sum(TransactionRecord.amount),
        )
        .filter(TransactionRecord.user_id == tx.user_id)
        .one()
    )

    geo_trail = []
    seen_devices = set()
    for r_tx, r_dec in reversed(recent_rows):
        seen_devices.add(r_tx.device_id)
        geo_trail.append(
            {
                "transaction_id": r_tx.transaction_id,
                "city": r_tx.city,
                "timestamp": r_tx.timestamp.isoformat(),
                "amount": r_tx.amount,
                "device_id": r_tx.device_id,
                "decision": r_dec.decision,
            }
        )

    online_features = request.app.state.feature_store.get_user_features(tx.user_id)

    return {
        "transaction": data,
        "user_profile": {
            "user_id": tx.user_id,
            "total_transactions": int(user_stats[0] or 0),
            "avg_amount": round(float(user_stats[1] or 0.0), 2),
            "max_amount": round(float(user_stats[2] or 0.0), 2),
            "total_volume": round(float(user_stats[3] or 0.0), 2),
            "known_devices": sorted(seen_devices),
            "online_features": online_features,
        },
        "recent_activity": recent_activity,
        "geo_trail": geo_trail,
    }


@router.post("/transactions/{transaction_id}/override")
def override_transaction_decision(
    transaction_id: str,
    payload: AnalystOverrideRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Allow fraud analyst to review & override a decision with immutable audit trail."""
    dec = (
        db.query(FraudDecisionRecord)
        .filter(FraudDecisionRecord.transaction_id == transaction_id)
        .first()
    )
    if not dec:
        raise HTTPException(status_code=404, detail=f"Transaction {transaction_id} not found")

    previous = dec.decision
    dec.analyst_override = payload.override_decision
    dec.analyst_notes = payload.notes
    db.add(
        AuditLogRecord(
            event_type="ANALYST_OVERRIDE",
            entity_id=transaction_id,
            actor=payload.actor,
            severity="INFO",
            details={
                "original_decision": previous,
                "override_decision": payload.override_decision,
                "notes": payload.notes,
            },
        )
    )
    db.commit()
    return {
        "transaction_id": transaction_id,
        "original_decision": previous,
        "analyst_override": payload.override_decision,
        "analyst_notes": payload.notes,
    }


@router.get("/dashboard/summary")
def dashboard_summary(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return real database-aggregated KPIs and chart series for the Overview Dashboard."""
    total_tx = db.query(func.count(FraudDecisionRecord.id)).scalar() or 0
    decision_rows = (
        db.query(FraudDecisionRecord.decision, func.count(FraudDecisionRecord.id))
        .group_by(FraudDecisionRecord.decision)
        .all()
    )
    counts = {d: int(c) for d, c in decision_rows}
    approved = counts.get("APPROVE", 0)
    challenged = counts.get("CHALLENGE", 0)
    blocked = counts.get("BLOCK", 0)
    suspicious = challenged + blocked

    # Actual vs simulated fraud detection rate (calculated when ground-truth labels exist)
    labeled_fraud = (
        db.query(func.count(TransactionRecord.id))
        .filter(TransactionRecord.is_fraud_simulated.is_(True))
        .scalar()
        or 0
    )
    caught_fraud = (
        db.query(func.count(TransactionRecord.id))
        .join(FraudDecisionRecord, TransactionRecord.transaction_id == FraudDecisionRecord.transaction_id)
        .filter(
            TransactionRecord.is_fraud_simulated.is_(True),
            FraudDecisionRecord.decision.in_(["CHALLENGE", "BLOCK"]),
        )
        .scalar()
        or 0
    )
    fraud_detection_rate = round((caught_fraud / labeled_fraud) * 100.0, 2) if labeled_fraud > 0 else 0.0

    # Latency stats from real persisted decisions (last 500) + rolling metrics tracker
    recent_latencies = [
        r[0]
        for r in db.query(FraudDecisionRecord.total_latency_ms)
        .order_by(desc(FraudDecisionRecord.created_at))
        .limit(500)
        .all()
    ]
    tracker_snap = request.app.state.metrics.snapshot()
    avg_latency_ms = (
        tracker_snap["latency_ms"]["avg"]
        if tracker_snap["sample_count"] > 0
        else (round(float(np.mean(recent_latencies)), 2) if recent_latencies else 0.0)
    )

    # Time series buckets (last 600 recent transactions grouped into up to 24 buckets)
    recent_events = (
        db.query(TransactionRecord.timestamp, TransactionRecord.amount, FraudDecisionRecord.decision, TransactionRecord.city)
        .join(FraudDecisionRecord, TransactionRecord.transaction_id == FraudDecisionRecord.transaction_id)
        .order_by(desc(TransactionRecord.timestamp))
        .limit(600)
        .all()
    )

    volume_over_time: list[dict[str, Any]] = []
    if recent_events:
        ordered = list(reversed(recent_events))
        bucket_size = max(1, len(ordered) // 18)
        for i in range(0, len(ordered), bucket_size):
            chunk = ordered[i : i + bucket_size]
            ts_label = chunk[-1][0].strftime("%H:%M:%S")
            b_app = sum(1 for c in chunk if c[2] == "APPROVE")
            b_chg = sum(1 for c in chunk if c[2] == "CHALLENGE")
            b_blk = sum(1 for c in chunk if c[2] == "BLOCK")
            volume_over_time.append(
                {
                    "time": ts_label,
                    "total": len(chunk),
                    "legitimate": b_app,
                    "suspicious": b_chg + b_blk,
                    "approved": b_app,
                    "challenged": b_chg,
                    "blocked": b_blk,
                    "amount": round(sum(c[1] for c in chunk), 0),
                }
            )

    # Fraud trends by city
    city_rows = (
        db.query(
            TransactionRecord.city,
            func.count(TransactionRecord.id).label("total"),
            func.sum(
                case(
                    (FraudDecisionRecord.decision.in_(["CHALLENGE", "BLOCK"]), 1),
                    else_=0,
                )
            ).label("flagged"),
            func.sum(
                case((FraudDecisionRecord.decision == "BLOCK", 1), else_=0)
            ).label("blocked"),
        )
        .join(FraudDecisionRecord, TransactionRecord.transaction_id == FraudDecisionRecord.transaction_id)
        .group_by(TransactionRecord.city)
        .order_by(desc("flagged"), desc("total"))
        .limit(10)
        .all()
    )
    fraud_by_city = [
        {
            "city": r.city,
            "total": int(r.total or 0),
            "flagged": int(r.flagged or 0),
            "blocked": int(r.blocked or 0),
            "legitimate": int((r.total or 0) - (r.flagged or 0)),
        }
        for r in city_rows
    ]

    # Amount distribution histogram (real SQL buckets)
    amt_buckets = [
        ("0–1K", 0, 1000),
        ("1K–5K", 1000, 5000),
        ("5K–15K", 5000, 15000),
        ("15K–50K", 15000, 50000),
        ("50K–1L", 50000, 100000),
        ("1L+", 100000, 1e12),
    ]
    amount_distribution = []
    for label, lo, hi in amt_buckets:
        tot_b = (
            db.query(func.count(TransactionRecord.id))
            .filter(TransactionRecord.amount >= lo, TransactionRecord.amount < hi)
            .scalar()
            or 0
        )
        flag_b = (
            db.query(func.count(TransactionRecord.id))
            .join(FraudDecisionRecord, TransactionRecord.transaction_id == FraudDecisionRecord.transaction_id)
            .filter(
                TransactionRecord.amount >= lo,
                TransactionRecord.amount < hi,
                FraudDecisionRecord.decision.in_(["CHALLENGE", "BLOCK"]),
            )
            .scalar()
            or 0
        )
        amount_distribution.append(
            {
                "bucket": label,
                "legitimate": int(tot_b - flag_b),
                "flagged": int(flag_b),
                "total": int(tot_b),
            }
        )

    return {
        "kpis": {
            "total_transactions": int(total_tx),
            "approved_transactions": approved,
            "challenged_transactions": challenged,
            "suspicious_transactions": suspicious,
            "blocked_transactions": blocked,
            "fraud_detection_rate": fraud_detection_rate,
            "avg_scoring_latency_ms": avg_latency_ms,
            "transactions_per_second": tracker_snap["tps_10s"],
            "labeled_fraud_count": int(labeled_fraud),
            "caught_fraud_count": int(caught_fraud),
        },
        "decision_distribution": [
            {"name": "APPROVE", "value": approved},
            {"name": "CHALLENGE", "value": challenged},
            {"name": "BLOCK", "value": blocked},
        ],
        "volume_over_time": volume_over_time,
        "fraud_by_city": fraud_by_city,
        "amount_distribution": amount_distribution,
    }


@router.get("/fraud/alerts")
def get_fraud_alerts(
    decision: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=300),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return suspicious (CHALLENGE and BLOCK) transactions with rule & action context."""
    q = (
        db.query(TransactionRecord, FraudDecisionRecord)
        .join(FraudDecisionRecord, TransactionRecord.transaction_id == FraudDecisionRecord.transaction_id)
        .filter(FraudDecisionRecord.decision.in_(["CHALLENGE", "BLOCK"]))
    )
    if decision in ("CHALLENGE", "BLOCK"):
        q = q.filter(FraudDecisionRecord.decision == decision)

    rows = q.order_by(desc(TransactionRecord.timestamp)).limit(limit).all()
    items = []
    for tx, dec in rows:
        item = _serialize_tx_summary(tx, dec)
        item["recommended_action"] = (
            "Block payment, freeze token & alert customer immediately"
            if dec.decision == "BLOCK"
            else "Require step-up OTP / biometric verification before settling"
        )
        items.append(item)

    return {"total": len(items), "items": items}


@router.get("/model/metrics")
def get_model_metrics(request: Request) -> dict[str, Any]:
    """Return active model evaluation metrics, comparison, ROC/PR curves, EDA, and thresholds."""
    model_service = request.app.state.model_service
    metadata = model_service.get_metadata()
    if not metadata:
        raise HTTPException(status_code=404, detail="Model metadata not found. Run ML training first.")
    _rules, thresholds = request.app.state.pipeline.refresh_config()
    metadata["active_thresholds"] = {
        "challenge_threshold": thresholds.challenge_threshold,
        "block_threshold": thresholds.block_threshold,
        "ml_weight": thresholds.ml_weight,
        "rule_weight": thresholds.rule_weight,
    }
    return metadata


@router.post("/model/upload-train")
def upload_csv_and_train(
    request: Request,
    file: UploadFile = File(...),
    use_smote: bool = Query(default=True),
) -> dict[str, Any]:
    """Upload a labeled CSV dataset, run full retraining pipeline, and hot-reload the best model."""
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Only .csv files are supported.")

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".csv") as tmp:
            shutil.copyfileobj(file.file, tmp)
            tmp_path = Path(tmp.name)

        metadata = train_and_evaluate(
            dataset_path=tmp_path,
            use_smote=use_smote,
            output_dir=Path(request.app.state.settings.model_dir),
        )
        request.app.state.model_service.load()

        with session_scope() as db:
            db.query(ModelRunRecord).update({ModelRunRecord.is_active: False})
            db.add(
                ModelRunRecord(
                    version=metadata["version"],
                    model_name=metadata["selected_model"],
                    is_active=True,
                    metrics=metadata["metrics"],
                )
            )
            db.add(
                AuditLogRecord(
                    event_type="MODEL_RETRAINED",
                    entity_id=metadata["version"],
                    actor="csv-upload",
                    severity="INFO",
                    details={
                        "filename": file.filename,
                        "selected_model": metadata["selected_model"],
                        "pr_auc": metadata["metrics"]["pr_auc"],
                        "recall": metadata["metrics"]["recall"],
                    },
                )
            )
        return {"status": "retrained_and_loaded", "metadata": metadata}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("CSV retraining failed")
        raise HTTPException(status_code=500, detail=f"Training failed: {exc}") from exc
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


@router.get("/system/health")
def system_health(request: Request, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return live measured connectivity, throughput, latency percentiles, DLQ, and worker health."""
    app_state = request.app.state
    db_health = check_db_health()
    redis_health = app_state.feature_store.health()
    model_health = app_state.model_service.health()
    kafka_health = app_state.kafka_bus.health() if app_state.kafka_bus else {"status": "disabled", "backend": "memory"}
    metrics_snap = app_state.metrics.snapshot()

    dlq_pending = (
        db.query(func.count(DeadLetterEventRecord.id))
        .filter(DeadLetterEventRecord.status == "PENDING")
        .scalar()
        or 0
    )
    dlq_total = db.query(func.count(DeadLetterEventRecord.id)).scalar() or 0
    tx_total = db.query(func.count(TransactionRecord.id)).scalar() or 0

    heartbeats = []
    if hasattr(app_state.feature_store, "get_heartbeats"):
        heartbeats = app_state.feature_store.get_heartbeats()

    embedded_worker = getattr(app_state, "stream_worker", None)
    worker_status = (
        {
            "worker_id": embedded_worker.worker_id,
            "status": embedded_worker.status,
            "processed_count": embedded_worker.processed_count,
            "dlq_count": embedded_worker.dlq_count,
            "last_processed_at": embedded_worker.last_processed_at,
        }
        if embedded_worker
        else (heartbeats[0] if heartbeats else {"worker_id": "none", "status": "standby", "processed_count": 0})
    )

    overall = (
        "healthy"
        if db_health["status"] == "healthy"
        and redis_health["status"] == "healthy"
        and model_health["status"] == "healthy"
        else "degraded"
    )

    return {
        "status": overall,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "stream_backend": app_state.settings.stream_backend,
        "services": {
            "database": db_health,
            "redis": redis_health,
            "kafka": kafka_health,
            "model": model_health,
            "worker": worker_status,
            "all_workers": heartbeats,
        },
        "counts": {
            "total_transactions": int(tx_total),
            "dlq_pending": int(dlq_pending),
            "dlq_total": int(dlq_total),
            "ws_clients": app_state.ws_manager.client_count,
        },
        "metrics": metrics_snap,
        "simulator": app_state.simulator.status(),
    }


@router.post("/simulator/start")
def start_simulator(payload: SimulatorStartRequest, request: Request) -> dict[str, Any]:
    return request.app.state.simulator.start(
        tps=payload.tps,
        fraud_rate=payload.fraud_rate,
        scenario=payload.scenario,
    )


@router.post("/simulator/stop")
def stop_simulator(request: Request) -> dict[str, Any]:
    return request.app.state.simulator.stop()


@router.get("/simulator/status")
def simulator_status(request: Request) -> dict[str, Any]:
    return request.app.state.simulator.status()


@router.get("/features/{user_id}")
def get_user_features(user_id: str, request: Request) -> dict[str, Any]:
    """Retrieve live online behavioral features from Redis for a given user."""
    return request.app.state.feature_store.get_user_features(user_id)


@router.get("/rules")
def list_rules(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = db.query(FraudRuleRecord).order_by(FraudRuleRecord.category, FraudRuleRecord.rule_id).all()
    return {
        "items": [
            {
                "rule_id": r.rule_id,
                "name": r.name,
                "description": r.description,
                "category": r.category,
                "weight": r.weight,
                "threshold_value": r.threshold_value,
                "secondary_threshold": r.secondary_threshold,
                "enabled": r.enabled,
                "updated_at": r.updated_at.isoformat() if r.updated_at else None,
            }
            for r in rows
        ]
    }


@router.put("/rules/{rule_id}")
def update_rule(
    rule_id: str,
    payload: RuleUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rule = db.get(FraudRuleRecord, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail=f"Rule {rule_id} not found")

    if payload.weight is not None:
        rule.weight = payload.weight
    if payload.threshold_value is not None:
        rule.threshold_value = payload.threshold_value
    if payload.secondary_threshold is not None:
        rule.secondary_threshold = payload.secondary_threshold
    if payload.enabled is not None:
        rule.enabled = payload.enabled

    db.add(
        AuditLogRecord(
            event_type="RULE_UPDATED",
            entity_id=rule_id,
            actor="operator",
            severity="INFO",
            details=payload.model_dump(exclude_none=True),
        )
    )
    db.commit()
    request.app.state.pipeline.refresh_config(force=True)
    return {"rule_id": rule.rule_id, "status": "updated", "enabled": rule.enabled, "weight": rule.weight, "threshold_value": rule.threshold_value}


@router.get("/config/thresholds")
def get_thresholds(request: Request) -> dict[str, Any]:
    _rules, th = request.app.state.pipeline.refresh_config()
    return {
        "challenge_threshold": th.challenge_threshold,
        "block_threshold": th.block_threshold,
        "ml_weight": th.ml_weight,
        "rule_weight": th.rule_weight,
    }


@router.put("/config/thresholds")
def update_thresholds(
    payload: ThresholdUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cfg = db.get(SystemConfigRecord, "thresholds")
    val = payload.model_dump()
    if cfg is None:
        db.add(SystemConfigRecord(key="thresholds", value=val))
    else:
        cfg.value = val
    db.add(
        AuditLogRecord(
            event_type="THRESHOLDS_UPDATED",
            entity_id="thresholds",
            actor="operator",
            severity="INFO",
            details=val,
        )
    )
    db.commit()
    request.app.state.pipeline.refresh_config(force=True)
    return {"status": "updated", **val}


@router.get("/dlq")
def list_dlq_events(
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    q = db.query(DeadLetterEventRecord)
    if status:
        q = q.filter(DeadLetterEventRecord.status == status.upper())
    rows = q.order_by(desc(DeadLetterEventRecord.created_at)).limit(limit).all()
    return {
        "total": len(rows),
        "items": [
            {
                "id": r.id,
                "kafka_topic": r.kafka_topic,
                "kafka_partition": r.kafka_partition,
                "kafka_offset": r.kafka_offset,
                "transaction_id": r.transaction_id,
                "error_type": r.error_type,
                "error_message": r.error_message,
                "raw_payload": r.raw_payload,
                "retry_count": r.retry_count,
                "status": r.status,
                "created_at": r.created_at.isoformat(),
                "replayed_at": r.replayed_at.isoformat() if r.replayed_at else None,
            }
            for r in rows
        ],
    }


@router.post("/dlq/replay")
def replay_dlq_events(
    payload: DLQReplayRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    q = db.query(DeadLetterEventRecord).filter(DeadLetterEventRecord.status == "PENDING")
    if payload.event_ids:
        q = q.filter(DeadLetterEventRecord.id.in_(payload.event_ids))
    elif not payload.replay_all_pending:
        raise HTTPException(status_code=400, detail="Provide event_ids or set replay_all_pending=true")

    events = q.order_by(DeadLetterEventRecord.id).all()
    replayed = 0
    failed = 0
    kafka_bus = request.app.state.kafka_bus
    settings = request.app.state.settings

    for ev in events:
        try:
            raw = ev.raw_payload
            if settings.stream_backend == "kafka" and kafka_bus and kafka_bus._available:
                ok = kafka_bus.publish(settings.kafka_topic_raw, str(ev.transaction_id or "replay"), raw)
                if not ok:
                    raise RuntimeError("Kafka publish returned False")
            else:
                validated = TransactionInput.model_validate(raw)
                request.app.state.pipeline.score_transaction(validated.model_dump(mode="python"), source="dlq-replay")
            ev.status = "REPLAYED"
            ev.replayed_at = datetime.now(timezone.utc)
            ev.retry_count += 1
            replayed += 1
        except Exception as exc:
            ev.retry_count += 1
            ev.error_message = f"Replay failed: {exc}"
            failed += 1

    db.add(
        AuditLogRecord(
            event_type="DLQ_REPLAY",
            entity_id="dlq",
            actor="operator",
            severity="INFO",
            details={"replayed": replayed, "failed": failed},
        )
    )
    db.commit()
    return {"replayed": replayed, "failed": failed, "requested": len(events)}


@router.get("/audit-logs")
def list_audit_logs(
    limit: int = Query(default=60, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = db.query(AuditLogRecord).order_by(desc(AuditLogRecord.created_at)).limit(limit).all()
    return {
        "items": [
            {
                "id": r.id,
                "event_type": r.event_type,
                "entity_id": r.entity_id,
                "actor": r.actor,
                "severity": r.severity,
                "details": r.details,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }
