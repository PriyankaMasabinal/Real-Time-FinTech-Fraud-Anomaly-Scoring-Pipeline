"""Thread-safe rolling telemetry collector for real measured API/pipeline metrics."""

from __future__ import annotations

import threading
import time
from collections import deque

import numpy as np


class MetricsTracker:
    """Tracks real latencies, throughput (TPS), error counts, duplicates, and Kafka stats."""

    def __init__(self, window_size: int = 2000) -> None:
        self._lock = threading.Lock()
        self._start_time = time.time()
        self._total_latencies: deque[float] = deque(maxlen=window_size)
        self._inference_latencies: deque[float] = deque(maxlen=window_size)
        self._feature_latencies: deque[float] = deque(maxlen=window_size)
        self._rule_latencies: deque[float] = deque(maxlen=window_size)
        self._tx_timestamps: deque[float] = deque(maxlen=5000)

        self.events_processed: int = 0
        self.processing_failures: int = 0
        self.duplicates_blocked: int = 0
        self.late_events_count: int = 0
        self.kafka_messages_produced: int = 0
        self.kafka_messages_consumed: int = 0

    def record_scored(
        self,
        total_ms: float,
        feature_ms: float,
        inference_ms: float,
        rule_ms: float,
        is_late: bool = False,
    ) -> None:
        now = time.time()
        with self._lock:
            self._total_latencies.append(total_ms)
            self._feature_latencies.append(feature_ms)
            self._inference_latencies.append(inference_ms)
            self._rule_latencies.append(rule_ms)
            self._tx_timestamps.append(now)
            self.events_processed += 1
            if is_late:
                self.late_events_count += 1

    def record_duplicate(self) -> None:
        with self._lock:
            self.duplicates_blocked += 1

    def record_failure(self) -> None:
        with self._lock:
            self.processing_failures += 1

    def record_kafka_produced(self, count: int = 1) -> None:
        with self._lock:
            self.kafka_messages_produced += count

    def record_kafka_consumed(self, count: int = 1) -> None:
        with self._lock:
            self.kafka_messages_consumed += count

    @staticmethod
    def _percentiles(samples: deque[float]) -> dict[str, float]:
        if not samples:
            return {"avg": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0}
        arr = np.asarray(samples, dtype=np.float64)
        return {
            "avg": round(float(np.mean(arr)), 2),
            "p50": round(float(np.percentile(arr, 50)), 2),
            "p95": round(float(np.percentile(arr, 95)), 2),
            "p99": round(float(np.percentile(arr, 99)), 2),
            "max": round(float(np.max(arr)), 2),
        }

    def snapshot(self) -> dict:
        now = time.time()
        with self._lock:
            cutoff_10s = now - 10.0
            cutoff_60s = now - 60.0
            recent_10s = sum(1 for ts in self._tx_timestamps if ts >= cutoff_10s)
            recent_60s = sum(1 for ts in self._tx_timestamps if ts >= cutoff_60s)
            total_lat = self._percentiles(self._total_latencies)
            inf_lat = self._percentiles(self._inference_latencies)
            feat_lat = self._percentiles(self._feature_latencies)
            rule_lat = self._percentiles(self._rule_latencies)

            return {
                "uptime_sec": round(now - self._start_time, 1),
                "events_processed": self.events_processed,
                "processing_failures": self.processing_failures,
                "duplicates_blocked": self.duplicates_blocked,
                "late_events_count": self.late_events_count,
                "kafka_messages_produced": self.kafka_messages_produced,
                "kafka_messages_consumed": self.kafka_messages_consumed,
                "tps_10s": round(recent_10s / 10.0, 2),
                "tps_60s": round(recent_60s / 60.0, 2),
                "latency_ms": total_lat,
                "inference_ms": inf_lat,
                "feature_retrieval_ms": feat_lat,
                "rule_engine_ms": rule_lat,
                "sample_count": len(self._total_latencies),
            }
