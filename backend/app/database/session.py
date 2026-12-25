"""Database engine, session management, default seeders, and health check."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from backend.app.config import get_settings
from backend.app.database.models import Base, FraudRuleRecord, SystemConfigRecord

logger = logging.getLogger(__name__)

_engine = None
_SessionLocal = None


DEFAULT_FRAUD_RULES = [
    {
        "rule_id": "HIGH_VELOCITY_2M",
        "name": "Rapid Burst Velocity (2m)",
        "description": "Triggers when a user executes at least N transactions within a 2-minute sliding window.",
        "category": "velocity",
        "weight": 0.28,
        "threshold_value": 5.0,
        "secondary_threshold": None,
        "enabled": True,
    },
    {
        "rule_id": "HIGH_VELOCITY_1M",
        "name": "Ultra-Fast Burst (1m)",
        "description": "Triggers when a user executes at least N transactions within 60 seconds.",
        "category": "velocity",
        "weight": 0.22,
        "threshold_value": 3.0,
        "secondary_threshold": None,
        "enabled": True,
    },
    {
        "rule_id": "MULTI_CITY_2M",
        "name": "Multi-City Hopping (2m)",
        "description": "Triggers when transactions originate from N or more distinct cities inside 2 minutes.",
        "category": "geography",
        "weight": 0.34,
        "threshold_value": 3.0,
        "secondary_threshold": None,
        "enabled": True,
    },
    {
        "rule_id": "IMPOSSIBLE_TRAVEL",
        "name": "Impossible Geo-Velocity",
        "description": "Triggers when implied travel speed exceeds N km/h across a distance > 200 km.",
        "category": "geography",
        "weight": 0.30,
        "threshold_value": 650.0,
        "secondary_threshold": 200.0,
        "enabled": True,
    },
    {
        "rule_id": "AMOUNT_SPIKE_RATIO",
        "name": "Abnormal Amount Spike",
        "description": "Triggers when amount exceeds N× the user's historical average (minimum ₹5,000).",
        "category": "amount",
        "weight": 0.26,
        "threshold_value": 5.0,
        "secondary_threshold": 5000.0,
        "enabled": True,
    },
    {
        "rule_id": "VERY_HIGH_AMOUNT",
        "name": "Extreme Single Amount",
        "description": "Triggers when a single transaction exceeds ₹N absolute threshold.",
        "category": "amount",
        "weight": 0.22,
        "threshold_value": 75000.0,
        "secondary_threshold": None,
        "enabled": True,
    },
    {
        "rule_id": "REPEATED_FAILURES_10M",
        "name": "Repeated Failed Attempts",
        "description": "Triggers when N or more failed transactions occur in the preceding 10 minutes.",
        "category": "behavior",
        "weight": 0.28,
        "threshold_value": 3.0,
        "secondary_threshold": None,
        "enabled": True,
    },
    {
        "rule_id": "NEW_DEVICE_HIGH_VALUE",
        "name": "Unrecognized Device High-Value",
        "description": "Triggers when a new device (unseen in 24h) initiates a payment above ₹N.",
        "category": "device",
        "weight": 0.24,
        "threshold_value": 15000.0,
        "secondary_threshold": None,
        "enabled": True,
    },
    {
        "rule_id": "NIGHT_ANOMALY_SPIKE",
        "name": "Unusual Night Spend Spike",
        "description": "Triggers between 00:00–05:59 UTC when amount exceeds N× user average.",
        "category": "timing",
        "weight": 0.18,
        "threshold_value": 3.0,
        "secondary_threshold": 5000.0,
        "enabled": True,
    },
    {
        "rule_id": "HIGH_RISK_MERCHANT_NEW_CITY",
        "name": "High-Risk Merchant + New City",
        "description": "Triggers for high-risk merchant categories (score >= N) from a city new to the user.",
        "category": "behavior",
        "weight": 0.18,
        "threshold_value": 0.70,
        "secondary_threshold": None,
        "enabled": True,
    },
]


def get_engine(database_url: str | None = None):
    global _engine, _SessionLocal
    if _engine is None or database_url is not None:
        url = database_url or get_settings().database_url
        kwargs: dict = {"pool_pre_ping": True, "future": True}
        if url.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
        else:
            kwargs.update({"pool_size": 15, "max_overflow": 25, "pool_recycle": 1800})
        engine = create_engine(url, **kwargs)
        if database_url is None:
            _engine = engine
            _SessionLocal = sessionmaker(bind=_engine, autocommit=False, autoflush=False, expire_on_commit=False)
        return engine
    return _engine


def get_session_factory():
    global _SessionLocal
    if _SessionLocal is None:
        get_engine()
    return _SessionLocal


def get_db() -> Generator[Session, None, None]:
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    db = get_session_factory()()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_db(database_url: str | None = None) -> None:
    """Create tables and idempotently seed default fraud rules and thresholds."""
    engine = get_engine(database_url)
    Base.metadata.create_all(bind=engine)

    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    settings = get_settings()
    with factory() as db:
        existing_ids = {r.rule_id for r in db.query(FraudRuleRecord.rule_id).all()}
        for rule_def in DEFAULT_FRAUD_RULES:
            if rule_def["rule_id"] not in existing_ids:
                db.add(FraudRuleRecord(**rule_def))

        if db.get(SystemConfigRecord, "thresholds") is None:
            db.add(
                SystemConfigRecord(
                    key="thresholds",
                    value={
                        "challenge_threshold": settings.challenge_threshold,
                        "block_threshold": settings.block_threshold,
                        "ml_weight": settings.ml_weight,
                        "rule_weight": settings.rule_weight,
                    },
                )
            )
        db.commit()
    logger.info("Database schema initialized and default rules/thresholds verified.")


def check_db_health() -> dict:
    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "healthy", "dialect": engine.dialect.name}
    except Exception as exc:
        logger.warning("Database health check failed: %s", exc)
        return {"status": "unhealthy", "error": str(exc)}
