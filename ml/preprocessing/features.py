"""Canonical feature schema and strictly causal feature engineering utilities.

Shared between offline ML training (batch mode) and online FastAPI/Redis scoring
to eliminate training/serving skew and prevent future-data leakage.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

# Exact ordered list of numeric features fed to ML models.
FEATURE_COLUMNS: list[str] = [
    "amount",
    "log_amount",
    "tx_count_1m",
    "tx_count_2m",
    "tx_count_10m",
    "tx_count_24h",
    "spend_1m",
    "spend_10m",
    "spend_24h",
    "unique_cities_2m",
    "unique_cities_10m",
    "unique_devices_24h",
    "failed_count_10m",
    "avg_amount_hist",
    "amount_deviation_ratio",
    "amount_zscore",
    "time_since_prev_tx_sec",
    "is_first_tx",
    "is_new_device",
    "is_new_city",
    "geo_distance_km",
    "geo_velocity_kmh",
    "hour_of_day",
    "day_of_week",
    "is_weekend",
    "is_night_tx",
    "is_upi",
    "is_failed_status",
    "merchant_risk_score",
]

# Real Indian metropolitan coordinates for realistic geo-velocity / impossible-travel math.
CITY_COORDINATES: dict[str, tuple[float, float]] = {
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Bengaluru": (12.9716, 77.5946),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Kolkata": (22.5726, 88.3639),
    "Pune": (18.5204, 73.8567),
    "Ahmedabad": (23.0225, 72.5714),
    "Jaipur": (26.9124, 75.7873),
    "Surat": (21.1702, 72.8311),
    "Lucknow": (26.8467, 80.9462),
    "Kochi": (9.9312, 76.2673),
    "Chandigarh": (30.7333, 76.7794),
    "Indore": (22.7196, 75.8577),
    "Nagpur": (21.1458, 79.0882),
    "Dubai": (25.2048, 55.2708),
    "Singapore": (1.3521, 103.8198),
    "London": (51.5072, -0.1276),
}

# Prior domain risk weights for merchant categories (low-leakage static lookup).
MERCHANT_CATEGORY_RISK: dict[str, float] = {
    "grocery": 0.12,
    "utilities": 0.10,
    "dining": 0.18,
    "fuel": 0.15,
    "healthcare": 0.14,
    "education": 0.12,
    "retail": 0.28,
    "travel": 0.42,
    "electronics": 0.55,
    "p2p_transfer": 0.48,
    "gaming": 0.62,
    "crypto_exchange": 0.85,
    "international_wire": 0.88,
    "jewelry": 0.72,
    "wallet_topup": 0.45,
}


def get_city_coords(city: str, lat: float | None = None, lon: float | None = None) -> tuple[float, float]:
    """Return latitude/longitude for a city, falling back to Mumbai if unknown."""
    if lat is not None and lon is not None and not (math.isnan(lat) or math.isnan(lon)):
        return float(lat), float(lon)
    return CITY_COORDINATES.get(city, (19.0760, 72.8777))


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in kilometers between two coordinates."""
    r = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def parse_timestamp(ts: Any) -> datetime:
    """Parse ISO string or datetime into UTC-aware datetime."""
    if isinstance(ts, datetime):
        if ts.tzinfo is None:
            return ts.replace(tzinfo=timezone.utc)
        return ts.astimezone(timezone.utc)
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(float(ts), tz=timezone.utc)
    text = str(ts).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def merchant_risk(category: str) -> float:
    return MERCHANT_CATEGORY_RISK.get((category or "").strip().lower(), 0.30)


@dataclass
class _UserHistoryState:
    events_24h: deque[tuple[float, float, str, str, str]] = field(default_factory=deque)
    # tuple: (epoch_sec, amount, city, device_id, status)
    tx_count_total: int = 0
    sum_amount: float = 0.0
    sum_sq_amount: float = 0.0
    last_ts: float | None = None
    last_lat: float | None = None
    last_lon: float | None = None
    seen_cities: set[str] = field(default_factory=set)
    seen_devices: set[str] = field(default_factory=set)


def build_causal_features_batch(records: list[dict[str, Any]]) -> tuple[list[dict[str, float]], list[dict[str, Any]]]:
    """Compute strictly causal rolling features for a batch of transactions.

    Events are sorted in ascending (timestamp, transaction_id) order. For each
    transaction, features reflect ONLY strictly prior events (< current index),
    guaranteeing zero future information leakage.
    """
    enriched = []
    for idx, rec in enumerate(records):
        dt = parse_timestamp(rec["timestamp"])
        enriched.append((dt.timestamp(), str(rec.get("transaction_id", idx)), dt, rec))
    enriched.sort(key=lambda item: (item[0], item[1]))

    user_states: dict[str, _UserHistoryState] = {}
    feature_rows: list[dict[str, float]] = []
    ordered_records: list[dict[str, Any]] = []

    for ts_sec, _tx_id, dt, rec in enriched:
        user_id = str(rec["user_id"])
        amount = float(rec.get("amount", 0.0) or 0.0)
        city = str(rec.get("city", "Unknown"))
        device_id = str(rec.get("device_id", "unknown"))
        status = str(rec.get("transaction_status", "INITIATED")).upper()
        payment_method = str(rec.get("payment_method", "UPI")).upper()
        category = str(rec.get("merchant_category", "retail"))
        lat, lon = get_city_coords(city, rec.get("latitude"), rec.get("longitude"))

        state = user_states.get(user_id)
        if state is None:
            state = _UserHistoryState()
            user_states[user_id] = state

        # Evict events older than 24h strictly before current event time
        cutoff_24h = ts_sec - 86400.0
        while state.events_24h and state.events_24h[0][0] < cutoff_24h:
            state.events_24h.popleft()

        cutoff_10m = ts_sec - 600.0
        cutoff_2m = ts_sec - 120.0
        cutoff_1m = ts_sec - 60.0

        tx_1m = tx_2m = tx_10m = tx_24h = 0
        spend_1m = spend_10m = spend_24h = 0.0
        failed_10m = 0
        cities_2m: set[str] = set()
        cities_10m: set[str] = set()
        devices_24h: set[str] = set()

        for ev_ts, ev_amt, ev_city, ev_dev, ev_status in state.events_24h:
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

        # Include current city/device context in unique counts for rule alignment
        cities_2m_incl = len(cities_2m | {city})
        cities_10m_incl = len(cities_10m | {city})
        devices_24h_incl = len(devices_24h | {device_id})

        if state.tx_count_total > 0:
            avg_hist = state.sum_amount / state.tx_count_total
            var_hist = max(0.0, (state.sum_sq_amount / state.tx_count_total) - (avg_hist ** 2))
            std_hist = math.sqrt(var_hist)
            time_since_prev = max(0.0, ts_sec - (state.last_ts or ts_sec))
            is_first_tx = 0.0
            is_new_device = 0.0 if device_id in devices_24h else 1.0
            is_new_city = 0.0 if city in state.seen_cities else 1.0
            if state.last_lat is not None and state.last_lon is not None:
                geo_dist = haversine_km(state.last_lat, state.last_lon, lat, lon)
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
        zscore = (amount - avg_hist) / max(std_hist, 250.0) if state.tx_count_total >= 2 else 0.0
        hour = dt.hour
        dow = dt.weekday()

        feat = {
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

        feature_rows.append(feat)
        ordered_records.append(rec)

        # Update user history strictly AFTER computing current features
        state.events_24h.append((ts_sec, amount, city, device_id, status))
        state.tx_count_total += 1
        state.sum_amount += amount
        state.sum_sq_amount += amount * amount
        state.last_ts = ts_sec
        state.last_lat = lat
        state.last_lon = lon
        state.seen_cities.add(city)
        state.seen_devices.add(device_id)

    return feature_rows, ordered_records
