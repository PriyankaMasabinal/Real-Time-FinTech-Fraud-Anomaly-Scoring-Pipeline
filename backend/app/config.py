"""Centralized application configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    log_level: str = "INFO"
    log_format: str = "json"

    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000"

    # Database
    database_url: str = "postgresql+psycopg://fraud_user:fraud_pass@localhost:5432/fraud_db"

    # Redis
    redis_url: str = "redis://localhost:6379/0"
    redis_feature_ttl_sec: int = 172800

    # Streaming (kafka | memory)
    stream_backend: str = "kafka"
    kafka_bootstrap_servers: str = "localhost:9092"
    kafka_topic_raw: str = "transactions.raw"
    kafka_topic_scored: str = "transactions.scored"
    kafka_topic_dlq: str = "transactions.dlq"
    kafka_consumer_group: str = "fraud-scoring-workers"
    kafka_max_retries: int = 3
    max_allowed_lateness_sec: int = 300

    # ML Model
    model_dir: str = str(PROJECT_ROOT / "ml" / "saved_models")
    active_model_path: str = str(PROJECT_ROOT / "ml" / "saved_models" / "best_model.joblib")
    model_metadata_path: str = str(PROJECT_ROOT / "ml" / "saved_models" / "model_metadata.json")

    # Hybrid Decision Engine defaults
    ml_weight: float = 0.65
    rule_weight: float = 0.35
    challenge_threshold: float = 0.40
    block_threshold: float = 0.75
    max_rule_boost: float = 1.0

    # Simulator
    simulator_default_tps: float = 4.0
    simulator_default_fraud_rate: float = 0.08
    simulator_target_mode: str = "kafka"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
