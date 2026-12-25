"""Managed background transaction simulator controlled by FastAPI start/stop endpoints."""

from __future__ import annotations

import logging
import random
import threading
import time
from datetime import datetime, timezone
from typing import Any

from backend.app.config import Settings
from backend.app.services.metrics_tracker import MetricsTracker
from backend.app.services.scoring_pipeline import FraudScoringPipeline
from backend.app.streaming.kafka_client import KafkaBus
from simulator.transaction_generator import (
    build_user_profiles,
    generate_fraud_burst,
    generate_legitimate_tx,
)

logger = logging.getLogger(__name__)


class SimulatorService:
    def __init__(
        self,
        settings: Settings,
        pipeline: FraudScoringPipeline,
        kafka_bus: KafkaBus | None,
        metrics: MetricsTracker,
    ) -> None:
        self.settings = settings
        self.pipeline = pipeline
        self.kafka_bus = kafka_bus
        self.metrics = metrics
        self._profiles = build_user_profiles(num_users=160, seed=101)
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

        self.running: bool = False
        self.tps: float = settings.simulator_default_tps
        self.fraud_rate: float = settings.simulator_default_fraud_rate
        self.scenario: str | None = None
        self.emitted_total: int = 0
        self.started_at: str | None = None
        self.mode: str = "kafka"

    def start(self, tps: float = 4.0, fraud_rate: float = 0.10, scenario: str | None = None) -> dict[str, Any]:
        with self._lock:
            self.tps = max(0.5, min(50.0, float(tps)))
            self.fraud_rate = max(0.0, min(0.6, float(fraud_rate)))
            self.scenario = scenario
            if self._thread and self._thread.is_alive():
                return self.status()
            self._stop_event.clear()
            self.started_at = datetime.now(timezone.utc).isoformat()
            self.running = True
            self._thread = threading.Thread(target=self._run_loop, name="tx-simulator", daemon=True)
            self._thread.start()
            logger.info("Transaction simulator started (tps=%.1f, fraud_rate=%.2f)", self.tps, self.fraud_rate)
            return self.status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._stop_event.set()
            t = self._thread
        if t and t.is_alive():
            t.join(timeout=3.0)
        with self._lock:
            self.running = False
            logger.info("Transaction simulator stopped (emitted_total=%d)", self.emitted_total)
            return self.status()

    def _run_loop(self) -> None:
        rng = random.Random()
        use_kafka = (
            self.settings.stream_backend == "kafka"
            and self.kafka_bus is not None
            and self.kafka_bus._available
        )
        self.mode = "kafka" if use_kafka else "direct"

        while not self._stop_event.is_set():
            user = rng.choice(self._profiles)
            now = datetime.now(timezone.utc)
            if rng.random() < self.fraud_rate:
                batch = generate_fraud_burst(user, now, self.scenario, rng)
            else:
                batch = [generate_legitimate_tx(user, now, rng)]

            for tx in batch:
                if self._stop_event.is_set():
                    break
                try:
                    if use_kafka and self.kafka_bus is not None:
                        ok = self.kafka_bus.publish(self.settings.kafka_topic_raw, tx["user_id"], tx)
                        if ok:
                            self.metrics.record_kafka_produced(1)
                        else:
                            # Fallback if Kafka momentarily disconnected
                            self.pipeline.score_transaction(tx, source="simulator-fallback")
                    else:
                        self.pipeline.score_transaction(tx, source="simulator")
                    self.emitted_total += 1
                except Exception as exc:
                    logger.warning("Simulator emit error: %s", exc)
                    self.metrics.record_failure()

                interval = 1.0 / max(0.5, self.tps)
                self._stop_event.wait(interval)

        if use_kafka and self.kafka_bus is not None:
            self.kafka_bus.flush(1.0)
        self.running = False

    def status(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "mode": self.mode,
            "tps": self.tps,
            "fraud_rate": self.fraud_rate,
            "scenario": self.scenario,
            "emitted_total": self.emitted_total,
            "started_at": self.started_at,
        }
