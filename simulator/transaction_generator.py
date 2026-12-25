"""Realistic synthetic UPI & Card transaction generator with 7 fraud scenarios.

Supports:
  1. Offline CSV dataset generation for ML model training.
  2. Real-time streaming emission to Kafka/Redpanda OR HTTP scoring endpoint.
  3. Embedded user persona profiles so normal vs. anomalous behavior is realistic.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# Ensure repo root is importable
ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from ml.preprocessing.features import CITY_COORDINATES

DOMESTIC_CITIES = [
    "Mumbai", "Delhi", "Bengaluru", "Hyderabad", "Chennai", "Kolkata",
    "Pune", "Ahmedabad", "Jaipur", "Surat", "Lucknow", "Kochi",
    "Chandigarh", "Indore", "Nagpur",
]
HIGH_RISK_FOREIGN_CITIES = ["Dubai", "Singapore", "London"]

NORMAL_CATEGORIES = ["grocery", "utilities", "dining", "fuel", "healthcare", "education", "retail"]
HIGH_RISK_CATEGORIES = ["electronics", "crypto_exchange", "international_wire", "jewelry", "gaming", "p2p_transfer"]

PAYMENT_METHODS = ["UPI", "CREDIT_CARD", "DEBIT_CARD"]
TRANSACTION_TYPES = ["P2M", "P2P", "ONLINE_PURCHASE", "POS", "BILL_PAYMENT", "TRANSFER"]

FRAUD_SCENARIOS = [
    "high_frequency",
    "multi_city_velocity",
    "unusual_high_amount",
    "repeated_failed_attempts",
    "abnormal_spending",
    "suspicious_device_change",
    "unusual_timing_night",
]


@dataclass
class UserProfile:
    user_id: str
    home_city: str
    avg_amount: float
    std_amount: float
    primary_device: str
    secondary_device: str
    preferred_method: str
    home_ip_prefix: str
    recent_cities: list[str] = field(default_factory=list)


def _random_ip(prefix: str | None = None, rng: random.Random | None = None) -> str:
    r = rng or random
    if prefix:
        return f"{prefix}.{r.randint(1, 254)}"
    return f"{r.randint(11, 223)}.{r.randint(0, 255)}.{r.randint(0, 255)}.{r.randint(1, 254)}"


def build_user_profiles(num_users: int = 200, seed: int = 42) -> list[UserProfile]:
    rng = random.Random(seed)
    profiles: list[UserProfile] = []
    for i in range(1, num_users + 1):
        city = rng.choice(DOMESTIC_CITIES)
        avg_amt = round(rng.uniform(450.0, 4800.0), 2)
        std_amt = round(avg_amt * rng.uniform(0.28, 0.55), 2)
        pref = rng.choices(PAYMENT_METHODS, weights=[0.58, 0.24, 0.18], k=1)[0]
        ip_prefix = f"103.{rng.randint(10, 240)}.{rng.randint(1, 250)}"
        profiles.append(
            UserProfile(
                user_id=f"USR-{i:05d}",
                home_city=city,
                avg_amount=avg_amt,
                std_amount=std_amt,
                primary_device=f"DEV-{i:05d}-A",
                secondary_device=f"DEV-{i:05d}-B",
                preferred_method=pref,
                home_ip_prefix=ip_prefix,
                recent_cities=[city],
            )
        )
    return profiles


def _make_tx_dict(
    user: UserProfile,
    amount: float,
    city: str,
    device_id: str,
    ip_address: str,
    category: str,
    payment_method: str,
    tx_type: str,
    status: str,
    ts: datetime,
    is_fraud: int,
    scenario: str | None = None,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    r = rng or random
    lat, lon = CITY_COORDINATES.get(city, (19.0760, 72.8777))
    # Add tiny realistic GPS jitter
    lat = round(lat + r.uniform(-0.04, 0.04), 6)
    lon = round(lon + r.uniform(-0.04, 0.04), 6)
    return {
        "transaction_id": f"TXN-{uuid.uuid4().hex[:12].upper()}",
        "user_id": user.user_id,
        "amount": round(max(10.0, amount), 2),
        "currency": "INR",
        "transaction_type": tx_type,
        "merchant_id": f"MER-{category[:3].upper()}-{r.randint(100, 999)}",
        "merchant_category": category,
        "location": f"{city}, {'UAE' if city == 'Dubai' else 'SG' if city == 'Singapore' else 'UK' if city == 'London' else 'India'}",
        "city": city,
        "latitude": lat,
        "longitude": lon,
        "device_id": device_id,
        "ip_address": ip_address,
        "timestamp": ts.astimezone(timezone.utc).isoformat(),
        "payment_method": payment_method,
        "transaction_status": status,
        "is_fraud": int(is_fraud),
        "fraud_scenario": scenario or "legitimate",
    }


def generate_legitimate_tx(user: UserProfile, ts: datetime, rng: random.Random) -> dict[str, Any]:
    amount = max(45.0, rng.gauss(user.avg_amount, user.std_amount))
    # Occasional harmless higher spend (festival shopping, travel booking, electronics)
    r_spike = rng.random()
    if r_spike < 0.08:
        amount *= rng.uniform(2.0, 4.8)
    elif r_spike < 0.11:
        amount *= rng.uniform(4.5, 8.5)
    city = user.home_city if rng.random() < 0.82 else rng.choice(DOMESTIC_CITIES)
    device = user.primary_device if rng.random() < 0.84 else (
        user.secondary_device if rng.random() < 0.65 else f"DEV-NEW-{rng.randint(100, 999)}"
    )
    category = rng.choices(
        NORMAL_CATEGORIES + HIGH_RISK_CATEGORIES,
        weights=[15, 10, 14, 9, 8, 6, 14, 5, 3, 2, 3, 5, 6],
        k=1,
    )[0]
    method = user.preferred_method if rng.random() < 0.82 else rng.choice(PAYMENT_METHODS)
    tx_type = "P2M" if method == "UPI" and rng.random() < 0.65 else rng.choice(["P2P", "ONLINE_PURCHASE", "POS", "BILL_PAYMENT", "TRANSFER"])
    status = "SUCCESS" if rng.random() < 0.92 else "FAILED"
    ip_addr = _random_ip(user.home_ip_prefix, rng) if city == user.home_city else _random_ip(None, rng)
    return _make_tx_dict(
        user=user,
        amount=amount,
        city=city,
        device_id=device,
        ip_address=ip_addr,
        category=category,
        payment_method=method,
        tx_type=tx_type,
        status=status,
        ts=ts,
        is_fraud=0,
        scenario="legitimate",
        rng=rng,
    )


def generate_fraud_burst(
    user: UserProfile,
    base_ts: datetime,
    scenario: str | None,
    rng: random.Random,
) -> list[dict[str, Any]]:
    """Generate a coherent fraud event sequence (1 to 6 events) matching realistic attack patterns."""
    chosen = scenario or rng.choice(FRAUD_SCENARIOS)
    events: list[dict[str, Any]] = []
    rogue_device = f"DEV-ROGUE-{rng.randint(1000, 9999)}"
    rogue_ip = _random_ip(None, rng)
    mixed_categories = HIGH_RISK_CATEGORIES + ["retail", "travel", "dining", "wallet_topup"]

    if chosen == "high_frequency":
        count = rng.randint(5, 6)
        city = user.home_city if rng.random() < 0.45 else rng.choice(DOMESTIC_CITIES)
        for i in range(count):
            t = base_ts + timedelta(seconds=i * rng.uniform(6, 18))
            amt = user.avg_amount * rng.uniform(1.2, 4.2)
            events.append(
                _make_tx_dict(
                    user, amt, city, rogue_device if i >= 2 else user.primary_device,
                    rogue_ip, rng.choice(mixed_categories),
                    rng.choice(PAYMENT_METHODS), "ONLINE_PURCHASE",
                    "FAILED" if rng.random() < 0.18 else "SUCCESS", t, 1, chosen, rng
                )
            )

    elif chosen == "multi_city_velocity":
        cities = rng.sample(DOMESTIC_CITIES + HIGH_RISK_FOREIGN_CITIES, 3)
        for i, c in enumerate(cities):
            t = base_ts + timedelta(seconds=i * rng.uniform(18, 40))
            amt = user.avg_amount * rng.uniform(2.2, 8.5)
            events.append(
                _make_tx_dict(
                    user, amt, c, rogue_device if rng.random() < 0.75 else user.primary_device,
                    _random_ip(None, rng), rng.choice(mixed_categories),
                    rng.choice(["CREDIT_CARD", "UPI"]), "ONLINE_PURCHASE", "SUCCESS",
                    t, 1, chosen, rng
                )
            )

    elif chosen == "unusual_high_amount":
        amt = max(35000.0, user.avg_amount * rng.uniform(7.5, 28.0))
        cat = rng.choice(["jewelry", "crypto_exchange", "international_wire", "electronics", "travel", "p2p_transfer"])
        events.append(
            _make_tx_dict(
                user, amt, rng.choice(DOMESTIC_CITIES + HIGH_RISK_FOREIGN_CITIES),
                rogue_device if rng.random() < 0.8 else user.primary_device,
                rogue_ip, cat, rng.choice(["CREDIT_CARD", "UPI"]),
                "TRANSFER", "SUCCESS", base_ts, 1, chosen, rng
            )
        )

    elif chosen == "repeated_failed_attempts":
        fails = rng.randint(3, 4)
        city = rng.choice(DOMESTIC_CITIES)
        for i in range(fails):
            t = base_ts + timedelta(seconds=i * rng.uniform(12, 30))
            amt = user.avg_amount * rng.uniform(1.8, 5.5)
            events.append(
                _make_tx_dict(
                    user, amt, city, rogue_device, rogue_ip,
                    rng.choice(mixed_categories),
                    "CREDIT_CARD", "ONLINE_PURCHASE", "FAILED", t, 1, chosen, rng
                )
            )
        t_final = base_ts + timedelta(seconds=fails * 32 + rng.uniform(10, 25))
        events.append(
            _make_tx_dict(
                user, user.avg_amount * rng.uniform(4.5, 13.0), city, rogue_device, rogue_ip,
                rng.choice(mixed_categories), "CREDIT_CARD", "ONLINE_PURCHASE", "SUCCESS",
                t_final, 1, chosen, rng
            )
        )

    elif chosen == "abnormal_spending":
        for i, mult in enumerate([3.2, 5.8, 9.5]):
            t = base_ts + timedelta(seconds=i * rng.uniform(45, 110))
            events.append(
                _make_tx_dict(
                    user, user.avg_amount * mult, user.home_city,
                    rogue_device if i >= 1 else user.primary_device, rogue_ip,
                    rng.choice(mixed_categories), "UPI", "P2P", "SUCCESS",
                    t, 1, chosen, rng
                )
            )

    elif chosen == "suspicious_device_change":
        distant = rng.choice(HIGH_RISK_FOREIGN_CITIES + [c for c in DOMESTIC_CITIES if c != user.home_city])
        amt = max(20000.0, user.avg_amount * rng.uniform(5.5, 18.0))
        events.append(
            _make_tx_dict(
                user, amt, distant, rogue_device, rogue_ip,
                rng.choice(mixed_categories),
                rng.choice(["UPI", "CREDIT_CARD"]), "TRANSFER", "SUCCESS",
                base_ts, 1, chosen, rng
            )
        )

    else:  # unusual_timing_night
        night_ts = base_ts.replace(hour=rng.randint(1, 4), minute=rng.randint(0, 59))
        amt = max(16000.0, user.avg_amount * rng.uniform(4.8, 15.0))
        events.append(
            _make_tx_dict(
                user, amt, rng.choice(DOMESTIC_CITIES), rogue_device, rogue_ip,
                rng.choice(mixed_categories),
                rng.choice(["UPI", "CREDIT_CARD"]), "TRANSFER", "SUCCESS",
                night_ts, 1, "unusual_timing_night", rng
            )
        )

    return events


def generate_dataset(
    total_events: int = 18000,
    fraud_event_ratio: float = 0.065,
    num_users: int = 240,
    seed: int = 42,
    days_span: int = 14,
) -> list[dict[str, Any]]:
    """Generate a chronologically ordered synthetic dataset with realistic fraud imbalance."""
    rng = random.Random(seed)
    profiles = build_user_profiles(num_users=num_users, seed=seed)

    start_time = datetime(2026, 12, 10, 0, 0, 0, tzinfo=timezone.utc)
    span_seconds = days_span * 86400

    # Warm-up legitimate baseline transactions so every user has real history
    events: list[dict[str, Any]] = []
    warmup_per_user = 10
    for user in profiles:
        for j in range(warmup_per_user):
            offset = rng.uniform(0, span_seconds * 0.25)
            ts = start_time + timedelta(seconds=offset)
            # Bias legitimate transactions toward daytime hours
            hour = rng.choices(range(24), weights=[
                1, 1, 1, 1, 1, 2, 4, 6, 8, 9, 10, 10, 10, 9, 9, 8, 9, 10, 10, 9, 7, 5, 3, 2
            ], k=1)[0]
            ts = ts.replace(hour=hour, minute=rng.randint(0, 59), second=rng.randint(0, 59))
            events.append(generate_legitimate_tx(user, ts, rng))

    target_fraud = int(total_events * fraud_event_ratio)
    current_fraud = 0
    while len(events) < total_events:
        user = rng.choice(profiles)
        offset = rng.uniform(span_seconds * 0.12, span_seconds)
        ts = start_time + timedelta(seconds=offset)
        hour = rng.choices(range(24), weights=[
            1, 1, 1, 1, 1, 2, 4, 6, 8, 9, 10, 10, 10, 9, 9, 8, 9, 10, 10, 9, 7, 5, 3, 2
        ], k=1)[0]
        ts = ts.replace(hour=hour, minute=rng.randint(0, 59), second=rng.randint(0, 59))

        should_fraud = current_fraud < target_fraud and rng.random() < (fraud_event_ratio * 0.55)
        if should_fraud:
            burst = generate_fraud_burst(user, ts, None, rng)
            events.extend(burst)
            current_fraud += len(burst)
        else:
            events.append(generate_legitimate_tx(user, ts, rng))

    events.sort(key=lambda e: (e["timestamp"], e["transaction_id"]))
    return events


def save_dataset_csv(events: list[dict[str, Any]], output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not events:
        raise ValueError("Cannot save empty dataset")
    fieldnames = list(events[0].keys())
    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(events)
    return output_path


def run_cli_stream(
    mode: str,
    tps: float,
    fraud_rate: float,
    bootstrap_servers: str,
    topic: str,
    api_url: str,
    max_events: int | None = None,
) -> None:
    """Continuously emit simulated transactions to Kafka/Redpanda or FastAPI HTTP endpoint."""
    rng = random.Random()
    profiles = build_user_profiles(num_users=160, seed=101)
    producer = None
    httpx_client = None

    if mode == "kafka":
        from confluent_kafka import Producer
        producer = Producer({"bootstrap.servers": bootstrap_servers, "linger.ms": 5})
    else:
        import httpx
        httpx_client = httpx.Client(timeout=5.0)

    emitted = 0
    interval = 1.0 / max(0.2, tps)
    print(f"[Simulator] Streaming in mode={mode} target_tps={tps} fraud_rate={fraud_rate}")

    try:
        while max_events is None or emitted < max_events:
            user = rng.choice(profiles)
            now = datetime.now(timezone.utc)
            if rng.random() < fraud_rate:
                batch = generate_fraud_burst(user, now, None, rng)
            else:
                batch = [generate_legitimate_tx(user, now, rng)]

            for tx in batch:
                if max_events is not None and emitted >= max_events:
                    break
                if mode == "kafka" and producer is not None:
                    producer.produce(
                        topic,
                        key=tx["user_id"].encode("utf-8"),
                        value=json.dumps(tx).encode("utf-8"),
                    )
                    producer.poll(0)
                elif httpx_client is not None:
                    resp = httpx_client.post(f"{api_url.rstrip('/')}/api/v1/transactions/score", json=tx)
                    resp.raise_for_status()
                emitted += 1
                time.sleep(interval)
    except KeyboardInterrupt:
        print("\n[Simulator] Stopped by user.")
    finally:
        if producer is not None:
            producer.flush(5.0)
        if httpx_client is not None:
            httpx_client.close()
        print(f"[Simulator] Total emitted: {emitted}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="FinTech Fraud Transaction Simulator")
    parser.add_argument("--mode", choices=["csv", "kafka", "http"], default="csv")
    parser.add_argument("--output", default=str(ROOT_DIR / "ml" / "data" / "transactions.csv"))
    parser.add_argument("--events", type=int, default=18000)
    parser.add_argument("--tps", type=float, default=5.0)
    parser.add_argument("--fraud-rate", type=float, default=0.065)
    parser.add_argument("--bootstrap-servers", default=os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"))
    parser.add_argument("--topic", default=os.getenv("KAFKA_TOPIC_RAW", "transactions.raw"))
    parser.add_argument("--api-url", default="http://localhost:8000")
    args = parser.parse_args()

    if args.mode == "csv":
        data = generate_dataset(total_events=args.events, fraud_event_ratio=args.fraud_rate)
        path = save_dataset_csv(data, Path(args.output))
        fraud_cnt = sum(d["is_fraud"] for d in data)
        print(f"Generated {len(data)} transactions ({fraud_cnt} fraud, {fraud_cnt/len(data)*100:.2f}%) -> {path}")
    else:
        run_cli_stream(
            mode=args.mode,
            tps=args.tps,
            fraud_rate=args.fraud_rate,
            bootstrap_servers=args.bootstrap_servers,
            topic=args.topic,
            api_url=args.api_url,
            max_events=args.events if args.events else None,
        )
