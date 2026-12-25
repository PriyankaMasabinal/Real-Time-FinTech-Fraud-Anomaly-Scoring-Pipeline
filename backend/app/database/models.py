"""SQLAlchemy 2.0 ORM models for transactions, fraud decisions, DLQ, audit logs, and config."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class TransactionRecord(Base):
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transaction_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR", nullable=False)
    transaction_type: Mapped[str] = mapped_column(String(32), default="P2M", nullable=False)
    merchant_id: Mapped[str] = mapped_column(String(64), default="MER-UNKNOWN", nullable=False)
    merchant_category: Mapped[str] = mapped_column(String(64), default="retail", nullable=False, index=True)
    location: Mapped[str] = mapped_column(String(128), default="Mumbai, India", nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    ip_address: Mapped[str] = mapped_column(String(64), default="0.0.0.0", nullable=False)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    payment_method: Mapped[str] = mapped_column(String(32), default="UPI", nullable=False, index=True)
    transaction_status: Mapped[str] = mapped_column(String(24), default="SUCCESS", nullable=False)

    # Simulated ground-truth label ONLY (strictly separated from predicted decision)
    is_fraud_simulated: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    fraud_scenario: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_late_event: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    decision: Mapped[FraudDecisionRecord | None] = relationship(
        "FraudDecisionRecord",
        back_populates="transaction",
        uselist=False,
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("ix_transactions_user_ts", "user_id", "timestamp"),
    )


class FraudDecisionRecord(Base):
    __tablename__ = "fraud_decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transaction_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("transactions.transaction_id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    fraud_probability: Mapped[float] = mapped_column(Float, nullable=False)
    rule_risk_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    combined_risk_score: Mapped[float] = mapped_column(Float, nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    decision: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    analyst_override: Mapped[str | None] = mapped_column(String(16), nullable=True)
    analyst_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    triggered_rules: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    contributing_features: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    feature_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    decision_explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    model_version: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")

    feature_retrieval_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    model_inference_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    rule_engine_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    total_latency_ms: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False, index=True)

    transaction: Mapped[TransactionRecord] = relationship("TransactionRecord", back_populates="decision")


class AuditLogRecord(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(64), default="system", nullable=False)
    severity: Mapped[str] = mapped_column(String(16), default="INFO", nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False, index=True)


class DeadLetterEventRecord(Base):
    __tablename__ = "dead_letter_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kafka_topic: Mapped[str] = mapped_column(String(128), default="transactions.raw", nullable=False)
    kafka_partition: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kafka_offset: Mapped[int | None] = mapped_column(Integer, nullable=True)
    transaction_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    error_type: Mapped[str] = mapped_column(String(128), nullable=False)
    error_message: Mapped[str] = mapped_column(Text, nullable=False)
    raw_payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False, index=True)
    replayed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FraudRuleRecord(Base):
    __tablename__ = "fraud_rules"

    rule_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(32), default="velocity", nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False, default=0.20)
    threshold_value: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    secondary_threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class ModelRunRecord(Base):
    __tablename__ = "model_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    version: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class SystemConfigRecord(Base):
    __tablename__ = "system_config"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)
