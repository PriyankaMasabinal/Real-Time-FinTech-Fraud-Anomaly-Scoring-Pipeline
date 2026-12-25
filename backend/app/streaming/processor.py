"""Real-time Stream Processing Worker consuming Kafka/Redpanda raw events.

Can run:
  1. As a dedicated container / microservice: `python -m backend.app.streaming.processor`
  2. Embedded as a background daemon thread inside FastAPI for convenient local startup.

Reliability guarantees:
  - Manual consumer offset commits strictly AFTER successful scoring + persistence.
  - Bounded exponential retries before routing poison/failing events to Dead-Letter Queue
    (both `transactions.dlq` Kafka topic AND `dead_letter_events` PostgreSQL table).
  - Periodic heartbeat written to Redis so System Monitoring reflects true worker health.
  - Graceful SIGTERM/SIGINT shutdown.
"""

from __future__ import annotations

import json
import logging
import signal
import threading
import time
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from backend.app.config import Settings, get_settings
from backend.app.database.models import AuditLogRecord, DeadLetterEventRecord
from backend.app.database.session import init_db, session_scope
from backend.app.features.store import RedisFeatureStore
from backend.app.fraud_rules.engine import FraudRuleEngine
from backend.app.logging_config import configure_logging
from backend.app.schemas.transaction import TransactionInput
from backend.app.services.metrics_tracker import MetricsTracker
from backend.app.services.model_service import FraudModelService
from backend.app.services.scoring_pipeline import FraudScoringPipeline
from backend.app.streaming.kafka_client import KafkaBus

logger = logging.getLogger(__name__)


class StreamProcessorWorker:
    def __init__(
        self,
        settings: Settings,
        pipeline: FraudScoringPipeline,
        kafka_bus: KafkaBus | None,
        worker_id: str = "stream-worker-1",
    ) -> None:
        self.settings = settings
        self.pipeline = pipeline
        self.kafka_bus = kafka_bus
        self.worker_id = worker_id
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.status: str = "stopped"
        self.last_processed_at: str | None = None
        self.processed_count: int = 0
        self.dlq_count: int = 0

    def start_background(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self.run, name=self.worker_id, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5.0)
        self.status = "stopped"

    def _send_to_dlq(
        self,
        topic: str,
        partition: int | None,
        offset: int | None,
        raw_payload: Any,
        error: Exception,
        retry_count: int,
    ) -> None:
        self.dlq_count += 1
        self.pipeline.metrics.record_failure()
        tx_id = raw_payload.get("transaction_id") if isinstance(raw_payload, dict) else None
        payload_dict = raw_payload if isinstance(raw_payload, dict) else {"raw_text": str(raw_payload)}

        dlq_envelope = {
            "source_topic": topic,
            "partition": partition,
            "offset": offset,
            "transaction_id": tx_id,
            "error_type": type(error).__name__,
            "error_message": str(error)[:500],
            "retry_count": retry_count,
            "failed_at": datetime.now(timezone.utc).isoformat(),
            "payload": payload_dict,
        }

        if self.kafka_bus is not None:
            self.kafka_bus.publish(
                self.settings.kafka_topic_dlq,
                str(tx_id or "dlq"),
                dlq_envelope,
            )

        try:
            with session_scope() as db:
                db.add(
                    DeadLetterEventRecord(
                        kafka_topic=topic,
                        kafka_partition=partition,
                        kafka_offset=offset,
                        transaction_id=tx_id,
                        error_type=type(error).__name__,
                        error_message=str(error)[:1000],
                        raw_payload=payload_dict,
                        retry_count=retry_count,
                        status="PENDING",
                    )
                )
                db.add(
                    AuditLogRecord(
                        event_type="DLQ_EVENT_ROUTED",
                        entity_id=tx_id,
                        actor=self.worker_id,
                        severity="ERROR",
                        details={"error_type": type(error).__name__, "message": str(error)[:300]},
                    )
                )
        except Exception as db_exc:
            logger.error("Failed persisting DLQ event to DB: %s", db_exc)

    def _emit_heartbeat(self) -> None:
        try:
            if hasattr(self.pipeline.feature_store, "set_heartbeat"):
                self.pipeline.feature_store.set_heartbeat(
                    self.worker_id,
                    {
                        "worker_id": self.worker_id,
                        "status": self.status,
                        "processed_count": self.processed_count,
                        "dlq_count": self.dlq_count,
                        "last_processed_at": self.last_processed_at,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    },
                    ttl_sec=25,
                )
        except Exception:
            pass

    def run(self) -> None:
        try:
            from confluent_kafka import Consumer
        except ImportError:
            logger.error("confluent-kafka not installed; stream worker exiting.")
            self.status = "error"
            return

        consumer = Consumer(
            {
                "bootstrap.servers": self.settings.kafka_bootstrap_servers,
                "group.id": self.settings.kafka_consumer_group,
                "auto.offset.reset": "earliest",
                "enable.auto.commit": False,
                "session.timeout.ms": 15000,
                "max.poll.interval.ms": 300000,
            }
        )
        consumer.subscribe([self.settings.kafka_topic_raw])
        self.status = "running"
        last_hb = 0.0
        logger.info("StreamProcessorWorker %s subscribed to %s", self.worker_id, self.settings.kafka_topic_raw)

        try:
            while not self._stop_event.is_set():
                now = time.time()
                if now - last_hb >= 5.0:
                    self._emit_heartbeat()
                    last_hb = now

                msg = consumer.poll(timeout=0.4)
                if msg is None:
                    continue
                if msg.error():
                    logger.warning("Kafka poll error: %s", msg.error())
                    time.sleep(0.5)
                    continue

                self.pipeline.metrics.record_kafka_consumed(1)
                raw_bytes = msg.value()
                try:
                    raw_obj = json.loads(raw_bytes.decode("utf-8"))
                except Exception as exc:
                    self._send_to_dlq(
                        msg.topic(),
                        msg.partition(),
                        msg.offset(),
                        raw_bytes.decode("utf-8", errors="replace"),
                        exc,
                        0,
                    )
                    consumer.commit(message=msg, asynchronous=False)
                    continue

                # Validate + process with bounded retry before DLQ
                success = False
                last_err: Exception | None = None
                attempts = 0
                for attempt in range(1, self.settings.kafka_max_retries + 1):
                    attempts = attempt
                    try:
                        validated = TransactionInput.model_validate(raw_obj)
                        self.pipeline.score_transaction(
                            validated.model_dump(mode="python"),
                            source=self.worker_id,
                            persist=True,
                            publish_scored=True,
                        )
                        self.processed_count += 1
                        self.last_processed_at = datetime.now(timezone.utc).isoformat()
                        success = True
                        break
                    except ValidationError as exc:
                        # Schema violations are non-retryable -> send straight to DLQ
                        last_err = exc
                        break
                    except Exception as exc:
                        last_err = exc
                        logger.warning(
                            "Transient error processing offset=%s attempt=%d/%d: %s",
                            msg.offset(),
                            attempt,
                            self.settings.kafka_max_retries,
                            exc,
                        )
                        time.sleep(min(0.2 * (2 ** (attempt - 1)), 1.5))

                if not success and last_err is not None:
                    self._send_to_dlq(
                        msg.topic(),
                        msg.partition(),
                        msg.offset(),
                        raw_obj,
                        last_err,
                        attempts,
                    )

                # Commit offset strictly after either successful scoring or DLQ persistence
                consumer.commit(message=msg, asynchronous=False)
        except Exception as exc:
            logger.exception("Fatal error in StreamProcessorWorker: %s", exc)
            self.status = "error"
        finally:
            self.status = "stopped"
            self._emit_heartbeat()
            consumer.close()
            logger.info("StreamProcessorWorker %s shut down cleanly.", self.worker_id)


def main() -> None:
    """Standalone CLI entry point for Docker stream-processor container."""
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    init_db()

    feature_store = RedisFeatureStore(settings.redis_url, settings.redis_feature_ttl_sec)
    model_service = FraudModelService(settings.active_model_path, settings.model_metadata_path)
    model_service.load()
    kafka_bus = KafkaBus(
        settings.kafka_bootstrap_servers,
        settings.kafka_topic_raw,
        settings.kafka_topic_scored,
        settings.kafka_topic_dlq,
    )
    kafka_bus.connect()
    kafka_bus.ensure_topics()

    pipeline = FraudScoringPipeline(
        settings=settings,
        feature_store=feature_store,
        model_service=model_service,
        rule_engine=FraudRuleEngine(),
        metrics=MetricsTracker(),
        ws_manager=None,
        kafka_bus=kafka_bus,
    )
    worker = StreamProcessorWorker(settings=settings, pipeline=pipeline, kafka_bus=kafka_bus, worker_id="kafka-worker-1")

    def _handle_stop(_sig, _frame):
        logger.info("Shutdown signal received; stopping stream worker...")
        worker.stop()

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)
    worker.run()


if __name__ == "__main__":
    main()
