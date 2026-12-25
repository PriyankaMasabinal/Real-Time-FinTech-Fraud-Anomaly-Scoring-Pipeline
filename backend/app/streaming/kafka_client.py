"""Kafka / Redpanda producer, admin topic helpers, and health diagnostics."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

logger = logging.getLogger(__name__)


class KafkaBus:
    """Thin resilient wrapper over confluent-kafka Producer & Cluster Metadata checks."""

    def __init__(self, bootstrap_servers: str, topic_raw: str, topic_scored: str, topic_dlq: str) -> None:
        self.bootstrap_servers = bootstrap_servers
        self.topic_raw = topic_raw
        self.topic_scored = topic_scored
        self.topic_dlq = topic_dlq
        self._producer = None
        self._available = False

    def connect(self) -> bool:
        try:
            from confluent_kafka import Producer
            self._producer = Producer(
                {
                    "bootstrap.servers": self.bootstrap_servers,
                    "linger.ms": 3,
                    "acks": "all",
                    "enable.idempotence": True,
                    "retries": 3,
                    "socket.timeout.ms": 2500,
                }
            )
            # Lightweight connectivity check
            md = self._producer.list_topics(timeout=2.0)
            self._available = md is not None
            logger.info("Connected to Kafka/Redpanda at %s (brokers=%d)", self.bootstrap_servers, len(md.brokers))
            return True
        except Exception as exc:
            logger.warning("Kafka/Redpanda unavailable at %s: %s", self.bootstrap_servers, exc)
            self._available = False
            return False

    def publish(self, topic: str, key: str, payload: dict[str, Any], flush: bool = False) -> bool:
        if self._producer is None:
            return False
        try:
            self._producer.produce(
                topic=topic,
                key=key.encode("utf-8"),
                value=json.dumps(payload, default=str).encode("utf-8"),
            )
            self._producer.poll(0)
            if flush:
                self._producer.flush(2.0)
            return True
        except Exception as exc:
            logger.error("Failed to publish message to topic=%s: %s", topic, exc)
            return False

    def flush(self, timeout: float = 3.0) -> None:
        if self._producer is not None:
            self._producer.flush(timeout)

    def ensure_topics(self) -> None:
        try:
            from confluent_kafka.admin import AdminClient, NewTopic
            admin = AdminClient({"bootstrap.servers": self.bootstrap_servers, "socket.timeout.ms": 3000})
            existing = set(admin.list_topics(timeout=3.0).topics.keys())
            desired = [
                NewTopic(self.topic_raw, num_partitions=3, replication_factor=1),
                NewTopic(self.topic_scored, num_partitions=3, replication_factor=1),
                NewTopic(self.topic_dlq, num_partitions=1, replication_factor=1),
            ]
            to_create = [t for t in desired if t.topic not in existing]
            if to_create:
                futures = admin.create_topics(to_create)
                for topic, fut in futures.items():
                    try:
                        fut.result()
                        logger.info("Created Kafka topic: %s", topic)
                    except Exception as exc:
                        logger.debug("Topic %s create notice: %s", topic, exc)
        except Exception as exc:
            logger.warning("Could not verify/create Kafka topics: %s", exc)

    def health(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        try:
            if self._producer is None:
                self.connect()
            if self._producer is None:
                return {"status": "unhealthy", "bootstrap_servers": self.bootstrap_servers, "error": "producer not initialized"}
            md = self._producer.list_topics(timeout=1.5)
            ping_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return {
                "status": "healthy",
                "bootstrap_servers": self.bootstrap_servers,
                "brokers": len(md.brokers),
                "topics": sorted(k for k in md.topics.keys() if not k.startswith("_")),
                "ping_ms": ping_ms,
            }
        except Exception as exc:
            return {
                "status": "unhealthy",
                "bootstrap_servers": self.bootstrap_servers,
                "error": str(exc),
            }
