"""Real-time Online Feature Store backed by Redis Sorted Sets & Hashes.

Design highlights:
  - Uses event-time epoch milliseconds as ZSET scores so out-of-order and late
    events are evaluated strictly against prior history (<= event_ts).
  - Single Redis pipeline round-trip keeps online feature retrieval ~1-2 ms.
  - Idempotency key SETNX prevents duplicate events from inflating rolling windows.
  - Includes an InMemoryFeatureStore with identical semantics for fast unit tests.
"""

from __future__ import annotations

import json
import logging
import math
import threading
import time
from collections import defaultdict, deque
from typing import Any, Protocol

import redis

from ml.preprocessing.features import (
    FEATURE_COLUMNS,
    get_city_coords,
    haversine_km,
    merchant_risk,
    parse_timestamp,
)

logger = logging.getLogger(__name__)


class FeatureStoreProtocol(Protocol):
    def check_and_mark_duplicate(self, transaction_id: str) -> bool: ...
    def compute_and_update(self, tx: dict[str, Any], max_lateness_sec: int = 300) -> tuple[dict[str, float], bool]: ...
    def get_user_features(self, user_id: str) -> dict[str, Any]: ...
    def health(self) -> dict[str, Any]: ...


def _build_feature_dict(
    tx: dict[str, Any],
    ts_sec: float,
    prior_events: list[tuple[float, float, str, str, str, float, float]],
    tx_count_total: int,
    sum_amount: float,
    sum_sq_amount: float,
    seen_cities: set[str],
    last_ts: float | None,
    last_lat: float | None,
    last_lon: float | None,
) -> dict[str, float]:
    amount = float(tx["amount"])
    city = str(tx["city"])
    device_id = str(tx["device_id"])
    status = str(tx.get("transaction_status", "SUCCESS")).upper()
    payment_method = str(tx.get("payment_method", "UPI")).upper()
    category = str(tx.get("merchant_category", "retail"))
    lat, lon = get_city_coords(city, tx.get("latitude"), tx.get("longitude"))
    dt = parse_timestamp(tx["timestamp"])

    cutoff_1m = ts_sec - 60.0
    cutoff_2m = ts_sec - 120.0
    cutoff_10m = ts_sec - 600.0
    cutoff_24h = ts_sec - 86400.0

    tx_1m = tx_2m = tx_10m = tx_24h = 0
    spend_1m = spend_10m = spend_24h = 0.0
    failed_10m = 0
    cities_2m: set[str] = set()
    cities_10m: set[str] = set()
    devices_24h: set[str] = set()

    for ev_ts, ev_amt, ev_city, ev_dev, ev_status, _elat, _elon in prior_events:
        if ev_ts < cutoff_24h or ev_ts > ts_sec:
            continue
        tx_24h += 1
        spend_24h += ev_amt
        devices_24h.add(ev_dev)
        if ev_ts >= cutoff_10m:
            tx_10m += 1
            spend_10m += ev_amt
            cities_10m.add(ev_city)
            if ev_status == "FAILED":
                failed_10m += 1
        if ev_ts >= cutoff_2m:
            tx_2m += 1
            cities_2m.add(ev_city)
        if ev_ts >= cutoff_1m:
            tx_1m += 1
            spend_1m += ev_amt

    cities_2m_incl = len(cities_2m | {city})
    cities_10m_incl = len(cities_10m | {city})
    devices_24h_incl = len(devices_24h | {device_id})

    if tx_count_total > 0:
        avg_hist = sum_amount / tx_count_total
        var_hist = max(0.0, (sum_sq_amount / tx_count_total) - (avg_hist ** 2))
        std_hist = math.sqrt(var_hist)
        time_since_prev = max(0.0, ts_sec - (last_ts if last_ts is not None else ts_sec))
        is_first_tx = 0.0
        is_new_device = 0.0 if device_id in devices_24h else 1.0
        is_new_city = 0.0 if city in seen_cities else 1.0
        if last_lat is not None and last_lon is not None:
            geo_dist = haversine_km(last_lat, last_lon, lat, lon)
            dt_hours = max(time_since_prev / 3600.0, 1.0 / 3600.0)
            geo_vel = min(geo_dist / dt_hours, 5000.0)
        else:
            geo_dist = 0.0
            geo_vel = 0.0
    else:
        avg_hist = amount
        std_hist = 0.0
        time_since_prev = 86400.0
        is_first_tx = 1.0
        is_new_device = 0.0
        is_new_city = 0.0
        geo_dist = 0.0
        geo_vel = 0.0

    dev_ratio = amount / max(avg_hist, 100.0)
    zscore = (amount - avg_hist) / max(std_hist, 250.0) if tx_count_total >= 2 else 0.0
    hour = dt.hour
    dow = dt.weekday()

    return {
        "amount": round(amount, 2),
        "log_amount": math.log1p(max(0.0, amount)),
        "tx_count_1m": float(tx_1m),
        "tx_count_2m": float(tx_2m),
        "tx_count_10m": float(tx_10m),
        "tx_count_24h": float(tx_24h),
        "spend_1m": round(spend_1m, 2),
        "spend_10m": round(spend_10m, 2),
        "spend_24h": round(spend_24h, 2),
        "unique_cities_2m": float(cities_2m_incl),
        "unique_cities_10m": float(cities_10m_incl),
        "unique_devices_24h": float(devices_24h_incl),
        "failed_count_10m": float(failed_10m),
        "avg_amount_hist": round(avg_hist, 2),
        "amount_deviation_ratio": round(min(dev_ratio, 100.0), 4),
        "amount_zscore": round(max(-10.0, min(zscore, 50.0)), 4),
        "time_since_prev_tx_sec": round(min(time_since_prev, 86400.0), 2),
        "is_first_tx": is_first_tx,
        "is_new_device": is_new_device,
        "is_new_city": is_new_city,
        "geo_distance_km": round(geo_dist, 2),
        "geo_velocity_kmh": round(geo_vel, 2),
        "hour_of_day": float(hour),
        "day_of_week": float(dow),
        "is_weekend": 1.0 if dow >= 5 else 0.0,
        "is_night_tx": 1.0 if 0 <= hour <= 5 else 0.0,
        "is_upi": 1.0 if "UPI" in payment_method else 0.0,
        "is_failed_status": 1.0 if status == "FAILED" else 0.0,
        "merchant_risk_score": merchant_risk(category),
    }


class RedisFeatureStore:
    """High-speed Redis online feature store using event-time ZSETs + user stat hashes."""

    def __init__(self, redis_url: str, feature_ttl_sec: int = 172800) -> None:
        self.redis_url = redis_url
        self.ttl_sec = feature_ttl_sec
        self.client = redis.Redis.from_url(
            redis_url,
            decode_responses=True,
            socket_connect_timeout=1.5,
            socket_timeout=1.5,
            health_check_interval=15,
        )

    def check_and_mark_duplicate(self, transaction_id: str) -> bool:
        """Return True if transaction_id was already processed within TTL."""
        key = f"tx:seen:{transaction_id}"
        was_set = self.client.set(key, "1", nx=True, ex=self.ttl_sec)
        return not bool(was_set)

    def compute_and_update(
        self,
        tx: dict[str, Any],
        max_lateness_sec: int = 300,
    ) -> tuple[dict[str, float], bool]:
        """Compute strictly causal features up to event_time and update Redis rolling state."""
        user_id = str(tx["user_id"])
        tx_id = str(tx["transaction_id"])
        dt = parse_timestamp(tx["timestamp"])
        ts_sec = dt.timestamp()
        ts_ms = int(ts_sec * 1000)
        now_sec = time.time()
        is_late = (now_sec - ts_sec) > max_lateness_sec

        city = str(tx["city"])
        amount = float(tx["amount"])
        device_id = str(tx["device_id"])
        status = str(tx.get("transaction_status", "SUCCESS")).upper()
        lat, lon = get_city_coords(city, tx.get("latitude"), tx.get("longitude"))

        zkey = f"user:events:{user_id}"
        hkey = f"user:stats:{user_id}"
        ckey = f"user:cities:{user_id}"

        cutoff_24h_ms = ts_ms - 86_400_000

        # Single pipelined read round-trip
        pipe = self.client.pipeline(transaction=False)
        pipe.zrangebyscore(zkey, cutoff_24h_ms, ts_ms, withscores=True)
        pipe.hgetall(hkey)
        pipe.smembers(ckey)
        raw_events, stats, seen_cities = pipe.execute()

        prior_events: list[tuple[float, float, str, str, str, float, float]] = []
        latest_prior_ts = None
        latest_prior_lat = None
        latest_prior_lon = None

        for member, score_ms in raw_events:
            parts = member.split("|")
            if len(parts) < 7:
                continue
            ev_tx_id = parts[0]
            if ev_tx_id == tx_id:
                continue
            ev_ts = float(score_ms) / 1000.0
            ev_amt = float(parts[1])
            ev_city = parts[2]
            ev_dev = parts[3]
            ev_status = parts[4]
            ev_lat = float(parts[5])
            ev_lon = float(parts[6])
            prior_events.append((ev_ts, ev_amt, ev_city, ev_dev, ev_status, ev_lat, ev_lon))
            if latest_prior_ts is None or ev_ts >= latest_prior_ts:
                latest_prior_ts = ev_ts
                latest_prior_lat = ev_lat
                latest_prior_lon = ev_lon

        tx_count_total = int(stats.get("tx_count_total", 0))
        sum_amount = float(stats.get("sum_amount", 0.0))
        sum_sq_amount = float(stats.get("sum_sq_amount", 0.0))
        last_ts = latest_prior_ts if latest_prior_ts is not None else (
            float(stats["last_ts"]) if "last_ts" in stats and float(stats["last_ts"]) <= ts_sec else None
        )
        last_lat = latest_prior_lat if latest_prior_lat is not None else (
            float(stats["last_lat"]) if "last_lat" in stats and last_ts is not None else None
        )
        last_lon = latest_prior_lon if latest_prior_lon is not None else (
            float(stats["last_lon"]) if "last_lon" in stats and last_ts is not None else None
        )

        features = _build_feature_dict(
            tx=tx,
            ts_sec=ts_sec,
            prior_events=prior_events,
            tx_count_total=tx_count_total,
            sum_amount=sum_amount,
            sum_sq_amount=sum_sq_amount,
            seen_cities=set(seen_cities or ()),
            last_ts=last_ts,
            last_lat=last_lat,
            last_lon=last_lon,
        )

        # Single pipelined write round-trip
        member = f"{tx_id}|{amount:.2f}|{city.replace('|', '_')}|{device_id.replace('|', '_')}|{status}|{lat:.5f}|{lon:.5f}"
        wpipe = self.client.pipeline(transaction=False)
        wpipe.zadd(zkey, {member: ts_ms})
        wpipe.zremrangebyscore(zkey, "-inf", int(now_sec * 1000) - 90_000_000)
        wpipe.expire(zkey, self.ttl_sec)
        wpipe.hincrby(hkey, "tx_count_total", 1)
        wpipe.hincrbyfloat(hkey, "sum_amount", amount)
        wpipe.hincrbyfloat(hkey, "sum_sq_amount", amount * amount)
        if not stats.get("last_ts") or ts_sec >= float(stats.get("last_ts", 0)):
            wpipe.hset(
                hkey,
                mapping={
                    "last_ts": str(ts_sec),
                    "last_city": city,
                    "last_lat": str(lat),
                    "last_lon": str(lon),
                    "last_device": device_id,
                    "last_amount": str(amount),
                },
            )
        wpipe.expire(hkey, self.ttl_sec)
        wpipe.sadd(ckey, city)
        wpipe.expire(ckey, self.ttl_sec)
        wpipe.execute()

        return features, is_late

    def get_user_features(self, user_id: str) -> dict[str, Any]:
        zkey = f"user:events:{user_id}"
        hkey = f"user:stats:{user_id}"
        ckey = f"user:cities:{user_id}"
        now_ms = int(time.time() * 1000)
        pipe = self.client.pipeline(transaction=False)
        pipe.zrangebyscore(zkey, now_ms - 86_400_000, "+inf", withscores=True)
        pipe.hgetall(hkey)
        pipe.smembers(ckey)
        raw_events, stats, seen_cities = pipe.execute()

        tx_1m = tx_10m = tx_24h = failed_10m = 0
        spend_1m = spend_10m = spend_24h = 0.0
        cities_10m: set[str] = set()
        devices_24h: set[str] = set()

        for member, score_ms in raw_events:
            parts = member.split("|")
            if len(parts) < 7:
                continue
            age_ms = now_ms - float(score_ms)
            amt = float(parts[1])
            city, dev, status = parts[2], parts[3], parts[4]
            tx_24h += 1
            spend_24h += amt
            devices_24h.add(dev)
            if age_ms <= 600_000:
                tx_10m += 1
                spend_10m += amt
                cities_10m.add(city)
                if status == "FAILED":
                    failed_10m += 1
            if age_ms <= 60_000:
                tx_1m += 1
                spend_1m += amt

        total_count = int(stats.get("tx_count_total", 0))
        sum_amt = float(stats.get("sum_amount", 0.0))
        avg_amt = sum_amt / total_count if total_count > 0 else 0.0

        return {
            "user_id": user_id,
            "source": "redis",
            "tx_count_total": total_count,
            "avg_amount_hist": round(avg_amt, 2),
            "tx_count_1m": tx_1m,
            "tx_count_10m": tx_10m,
            "tx_count_24h": tx_24h,
            "spend_1m": round(spend_1m, 2),
            "spend_10m": round(spend_10m, 2),
            "spend_24h": round(spend_24h, 2),
            "failed_count_10m": failed_10m,
            "unique_cities_10m": len(cities_10m),
            "unique_devices_24h": len(devices_24h),
            "seen_cities": sorted(seen_cities or ()),
            "last_city": stats.get("last_city"),
            "last_device": stats.get("last_device"),
            "last_amount": float(stats["last_amount"]) if "last_amount" in stats else None,
        }

    def set_heartbeat(self, worker_id: str, payload: dict[str, Any], ttl_sec: int = 30) -> None:
        self.client.set(f"worker:heartbeat:{worker_id}", json.dumps(payload), ex=ttl_sec)

    def get_heartbeats(self) -> list[dict[str, Any]]:
        keys = self.client.keys("worker:heartbeat:*")
        result = []
        for k in keys:
            raw = self.client.get(k)
            if raw:
                try:
                    result.append(json.loads(raw))
                except json.JSONDecodeError:
                    pass
        return result

    def health(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        try:
            self.client.ping()
            info = self.client.info("memory")
            keys_count = int(self.client.dbsize())
            ping_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return {
                "status": "healthy",
                "backend": "redis",
                "ping_ms": ping_ms,
                "used_memory_human": info.get("used_memory_human", "unknown"),
                "keys_count": keys_count,
            }
        except Exception as exc:
            logger.warning("Redis health check failed: %s", exc)
            return {"status": "unhealthy", "backend": "redis", "error": str(exc)}


class InMemoryFeatureStore:
    """Thread-safe in-memory mirror of RedisFeatureStore for unit tests & standalone mode."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seen: set[str] = set()
        self._events: dict[str, deque[tuple[float, float, str, str, str, float, float, str]]] = defaultdict(deque)
        self._stats: dict[str, dict[str, Any]] = defaultdict(
            lambda: {"tx_count_total": 0, "sum_amount": 0.0, "sum_sq_amount": 0.0, "cities": set()}
        )
        self._heartbeats: dict[str, dict[str, Any]] = {}

    def check_and_mark_duplicate(self, transaction_id: str) -> bool:
        with self._lock:
            if transaction_id in self._seen:
                return True
            self._seen.add(transaction_id)
            return False

    def compute_and_update(
        self,
        tx: dict[str, Any],
        max_lateness_sec: int = 300,
    ) -> tuple[dict[str, float], bool]:
        user_id = str(tx["user_id"])
        tx_id = str(tx["transaction_id"])
        dt = parse_timestamp(tx["timestamp"])
        ts_sec = dt.timestamp()
        is_late = (time.time() - ts_sec) > max_lateness_sec

        city = str(tx["city"])
        amount = float(tx["amount"])
        device_id = str(tx["device_id"])
        status = str(tx.get("transaction_status", "SUCCESS")).upper()
        lat, lon = get_city_coords(city, tx.get("latitude"), tx.get("longitude"))

        with self._lock:
            dq = self._events[user_id]
            st = self._stats[user_id]
            cutoff = ts_sec - 86400.0
            prior = [
                (ev[0], ev[1], ev[2], ev[3], ev[4], ev[5], ev[6])
                for ev in dq
                if cutoff <= ev[0] <= ts_sec and ev[7] != tx_id
            ]
            last_ts = max((p[0] for p in prior), default=st.get("last_ts"))
            last_ev = max(prior, key=lambda p: p[0]) if prior else None
            last_lat = last_ev[5] if last_ev else st.get("last_lat")
            last_lon = last_ev[6] if last_ev else st.get("last_lon")

            features = _build_feature_dict(
                tx=tx,
                ts_sec=ts_sec,
                prior_events=prior,
                tx_count_total=st["tx_count_total"],
                sum_amount=st["sum_amount"],
                sum_sq_amount=st["sum_sq_amount"],
                seen_cities=st["cities"],
                last_ts=last_ts if (last_ts is not None and last_ts <= ts_sec) else None,
                last_lat=last_lat,
                last_lon=last_lon,
            )

            dq.append((ts_sec, amount, city, device_id, status, lat, lon, tx_id))
            while len(dq) > 400:
                dq.popleft()
            st["tx_count_total"] += 1
            st["sum_amount"] += amount
            st["sum_sq_amount"] += amount * amount
            st["cities"].add(city)
            if "last_ts" not in st or ts_sec >= st["last_ts"]:
                st["last_ts"] = ts_sec
                st["last_city"] = city
                st["last_lat"] = lat
                st["last_lon"] = lon
                st["last_device"] = device_id
                st["last_amount"] = amount
            return features, is_late

    def get_user_features(self, user_id: str) -> dict[str, Any]:
        now = time.time()
        with self._lock:
            dq = list(self._events.get(user_id, []))
            st = self._stats.get(user_id, {"tx_count_total": 0, "sum_amount": 0.0, "cities": set()})
            tx_1m = tx_10m = tx_24h = failed_10m = 0
            spend_1m = spend_10m = spend_24h = 0.0
            cities_10m, devices_24h = set(), set()
            for ev in dq:
                age = now - ev[0]
                if age <= 86400:
                    tx_24h += 1
                    spend_24h += ev[1]
                    devices_24h.add(ev[3])
                if age <= 600:
                    tx_10m += 1
                    spend_10m += ev[1]
                    cities_10m.add(ev[2])
                    if ev[4] == "FAILED":
                        failed_10m += 1
                if age <= 60:
                    tx_1m += 1
                    spend_1m += ev[1]
            cnt = int(st.get("tx_count_total", 0))
            return {
                "user_id": user_id,
                "source": "memory",
                "tx_count_total": cnt,
                "avg_amount_hist": round(st.get("sum_amount", 0.0) / cnt, 2) if cnt else 0.0,
                "tx_count_1m": tx_1m,
                "tx_count_10m": tx_10m,
                "tx_count_24h": tx_24h,
                "spend_1m": round(spend_1m, 2),
                "spend_10m": round(spend_10m, 2),
                "spend_24h": round(spend_24h, 2),
                "failed_count_10m": failed_10m,
                "unique_cities_10m": len(cities_10m),
                "unique_devices_24h": len(devices_24h),
                "seen_cities": sorted(st.get("cities", set())),
                "last_city": st.get("last_city"),
                "last_device": st.get("last_device"),
                "last_amount": st.get("last_amount"),
            }

    def set_heartbeat(self, worker_id: str, payload: dict[str, Any], ttl_sec: int = 30) -> None:
        with self._lock:
            self._heartbeats[worker_id] = payload

    def get_heartbeats(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._heartbeats.values())

    def health(self) -> dict[str, Any]:
        return {
            "status": "healthy",
            "backend": "memory",
            "ping_ms": 0.05,
            "keys_count": len(self._stats),
        }
