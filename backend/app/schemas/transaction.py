"""Pydantic v2 request and response schemas for transaction scoring and management APIs."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class TransactionInput(BaseModel):
    transaction_id: str = Field(..., min_length=3, max_length=64)
    user_id: str = Field(..., min_length=2, max_length=64)
    amount: float = Field(..., gt=0, le=100_000_000)
    currency: str = Field(default="INR", min_length=3, max_length=8)
    transaction_type: str = Field(default="P2M", max_length=32)
    merchant_id: str = Field(default="MER-001", max_length=64)
    merchant_category: str = Field(default="retail", max_length=64)
    location: str | None = Field(default=None, max_length=128)
    city: str = Field(..., min_length=2, max_length=64)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    device_id: str = Field(..., min_length=2, max_length=64)
    ip_address: str = Field(default="0.0.0.0", max_length=64)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    payment_method: str = Field(default="UPI", max_length=32)
    transaction_status: str = Field(default="SUCCESS", max_length=24)
    # Optional simulated ground truth ONLY — never fed into the model or rule engine
    is_fraud: int | bool | None = Field(default=None)
    fraud_scenario: str | None = Field(default=None, max_length=64)

    @field_validator("timestamp", mode="before")
    @classmethod
    def ensure_utc_datetime(cls, value: Any) -> datetime:
        if isinstance(value, datetime):
            return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        if isinstance(value, str):
            text = value.strip()
            if text.endswith("Z"):
                text = text[:-1] + "+00:00"
            dt = datetime.fromisoformat(text)
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc)

    @field_validator("payment_method", "transaction_status", "currency")
    @classmethod
    def uppercase_fields(cls, value: str) -> str:
        return value.strip().upper()


class TriggeredRule(BaseModel):
    rule_id: str
    name: str
    category: str
    weight: float
    observed_value: float | str
    threshold_value: float | str
    description: str


class FeatureContribution(BaseModel):
    feature: str
    value: float
    contribution: float
    direction: Literal["increases_risk", "decreases_risk"]


class ScoreResponse(BaseModel):
    transaction_id: str
    user_id: str
    amount: float
    currency: str
    city: str
    payment_method: str
    timestamp: str
    fraud_probability: float
    rule_risk_score: float
    combined_risk_score: float
    risk_level: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    decision: Literal["APPROVE", "CHALLENGE", "BLOCK"]
    triggered_rules: list[TriggeredRule]
    contributing_features: list[FeatureContribution]
    decision_explanation: str
    model_version: str
    is_duplicate: bool = False
    is_late_event: bool = False
    is_fraud_simulated: bool | None = None
    fraud_scenario: str | None = None
    latency: dict[str, float]


class SimulatorStartRequest(BaseModel):
    tps: float = Field(default=4.0, ge=0.5, le=50.0)
    fraud_rate: float = Field(default=0.10, ge=0.0, le=0.60)
    scenario: str | None = Field(default=None)


class RuleUpdateRequest(BaseModel):
    weight: float | None = Field(default=None, ge=0.0, le=1.0)
    threshold_value: float | None = Field(default=None, gt=0)
    secondary_threshold: float | None = Field(default=None, gt=0)
    enabled: bool | None = None


class ThresholdUpdateRequest(BaseModel):
    challenge_threshold: float = Field(..., ge=0.10, le=0.85)
    block_threshold: float = Field(..., ge=0.25, le=0.98)
    ml_weight: float = Field(default=0.65, ge=0.1, le=1.0)
    rule_weight: float = Field(default=0.35, ge=0.0, le=0.9)

    @field_validator("block_threshold")
    @classmethod
    def validate_order(cls, v: float, info) -> float:
        challenge = info.data.get("challenge_threshold", 0.40)
        if v <= challenge:
            raise ValueError("block_threshold must be strictly greater than challenge_threshold")
        return v


class AnalystOverrideRequest(BaseModel):
    override_decision: Literal["APPROVE", "CHALLENGE", "BLOCK"]
    notes: str = Field(default="", max_length=500)
    actor: str = Field(default="fraud_analyst", max_length=64)


class DLQReplayRequest(BaseModel):
    event_ids: list[int] | None = None
    replay_all_pending: bool = False
