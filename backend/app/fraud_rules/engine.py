"""Configurable deterministic rule engine & hybrid risk decision combiner.

Combines ML fraud probability with weighted domain rules so that no single rule
is treated as automatic proof of fraud while corroborating signals reliably
escalate transactions to CHALLENGE or BLOCK.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class RuleConfig:
    rule_id: str
    name: str
    description: str
    category: str
    weight: float
    threshold_value: float
    secondary_threshold: float | None = None
    enabled: bool = True


@dataclass
class DecisionThresholds:
    challenge_threshold: float = 0.40
    block_threshold: float = 0.75
    ml_weight: float = 0.65
    rule_weight: float = 0.35


class FraudRuleEngine:
    """Evaluates live features against configurable risk rules and produces explainable decisions."""

    def evaluate_rules(
        self,
        features: dict[str, float],
        rules: list[RuleConfig],
    ) -> tuple[float, list[dict[str, Any]]]:
        triggered: list[dict[str, Any]] = []
        total_weight = 0.0

        for rule in rules:
            if not rule.enabled:
                continue
            hit = False
            observed: float | str = 0.0
            thresh = rule.threshold_value
            sec = rule.secondary_threshold

            rid = rule.rule_id
            if rid == "HIGH_VELOCITY_2M":
                # Include current transaction (+1)
                cnt = features.get("tx_count_2m", 0.0) + 1.0
                if cnt >= thresh:
                    hit, observed = True, int(cnt)
            elif rid == "HIGH_VELOCITY_1M":
                cnt = features.get("tx_count_1m", 0.0) + 1.0
                if cnt >= thresh:
                    hit, observed = True, int(cnt)
            elif rid == "MULTI_CITY_2M":
                cities = features.get("unique_cities_2m", 1.0)
                if cities >= thresh:
                    hit, observed = True, int(cities)
            elif rid == "IMPOSSIBLE_TRAVEL":
                vel = features.get("geo_velocity_kmh", 0.0)
                dist = features.get("geo_distance_km", 0.0)
                min_dist = sec if sec is not None else 200.0
                if vel >= thresh and dist >= min_dist:
                    hit, observed = True, f"{vel:.0f} km/h ({dist:.0f} km)"
            elif rid == "AMOUNT_SPIKE_RATIO":
                ratio = features.get("amount_deviation_ratio", 1.0)
                amt = features.get("amount", 0.0)
                is_first = features.get("is_first_tx", 1.0)
                min_amt = sec if sec is not None else 5000.0
                if is_first < 0.5 and ratio >= thresh and amt >= min_amt:
                    hit, observed = True, f"{ratio:.1f}x avg"
            elif rid == "VERY_HIGH_AMOUNT":
                amt = features.get("amount", 0.0)
                if amt >= thresh:
                    hit, observed = True, f"INR {amt:,.0f}"
            elif rid == "REPEATED_FAILURES_10M":
                fails = features.get("failed_count_10m", 0.0)
                if fails >= thresh:
                    hit, observed = True, int(fails)
            elif rid == "NEW_DEVICE_HIGH_VALUE":
                is_new = features.get("is_new_device", 0.0)
                amt = features.get("amount", 0.0)
                if is_new >= 0.5 and amt >= thresh:
                    hit, observed = True, f"New device, INR {amt:,.0f}"
            elif rid == "NIGHT_ANOMALY_SPIKE":
                is_night = features.get("is_night_tx", 0.0)
                ratio = features.get("amount_deviation_ratio", 1.0)
                amt = features.get("amount", 0.0)
                min_amt = sec if sec is not None else 5000.0
                if is_night >= 0.5 and ratio >= thresh and amt >= min_amt:
                    hit, observed = True, f"{ratio:.1f}x avg @ {int(features.get('hour_of_day', 0)):02d}:00 UTC"
            elif rid == "HIGH_RISK_MERCHANT_NEW_CITY":
                mrisk = features.get("merchant_risk_score", 0.0)
                new_city = features.get("is_new_city", 0.0)
                if mrisk >= thresh and new_city >= 0.5:
                    hit, observed = True, f"risk={mrisk:.2f} (new city)"

            if hit:
                total_weight += rule.weight
                triggered.append(
                    {
                        "rule_id": rule.rule_id,
                        "name": rule.name,
                        "category": rule.category,
                        "weight": round(rule.weight, 3),
                        "observed_value": observed,
                        "threshold_value": rule.threshold_value,
                        "description": rule.description,
                    }
                )

        rule_risk_score = min(1.0, round(total_weight, 4))
        return rule_risk_score, triggered

    def combine_decision(
        self,
        ml_probability: float,
        rule_risk_score: float,
        triggered_rules: list[dict[str, Any]],
        thresholds: DecisionThresholds,
    ) -> dict[str, Any]:
        """Combine ML probability and rule score transparently into APPROVE / CHALLENGE / BLOCK."""
        ml_p = max(0.0, min(1.0, float(ml_probability)))
        r_s = max(0.0, min(1.0, float(rule_risk_score)))

        w_sum = max(thresholds.ml_weight + thresholds.rule_weight, 1e-6)
        w_ml = thresholds.ml_weight / w_sum
        w_rule = thresholds.rule_weight / w_sum

        blended = (w_ml * ml_p) + (w_rule * r_s)

        # Mild corroboration boost when both ML and >=2 rules agree
        if ml_p >= 0.50 and len(triggered_rules) >= 2:
            blended += 0.08

        # Do not dilute very high-confidence ML predictions below BLOCK when rules are quiet
        if ml_p >= 0.85:
            combined = max(blended, ml_p * 0.92)
        else:
            combined = blended

        # Prevent a single triggered rule with very low ML probability from auto-blocking
        if len(triggered_rules) <= 1 and ml_p < 0.35:
            combined = min(combined, thresholds.block_threshold - 0.05)

        combined = round(max(0.0, min(1.0, combined)), 4)

        if combined >= thresholds.block_threshold:
            decision = "BLOCK"
            risk_level = "CRITICAL" if combined >= 0.88 else "HIGH"
        elif combined >= thresholds.challenge_threshold:
            decision = "CHALLENGE"
            risk_level = "HIGH" if combined >= (thresholds.challenge_threshold + thresholds.block_threshold) / 2.0 else "MEDIUM"
        else:
            decision = "APPROVE"
            risk_level = "LOW"

        # Human-readable audit explanation
        if decision == "APPROVE":
            if triggered_rules:
                explanation = (
                    f"Approved (combined score {combined:.2f}). ML fraud probability {ml_p*100:.1f}% is low; "
                    f"{len(triggered_rules)} minor rule signal(s) noted without strong corroboration."
                )
            else:
                explanation = (
                    f"Approved (combined score {combined:.2f}). ML fraud probability {ml_p*100:.1f}% "
                    f"and behavior aligns with user baseline."
                )
        elif decision == "CHALLENGE":
            rule_names = ", ".join(r["name"] for r in triggered_rules[:3]) or "elevated ML anomaly score"
            explanation = (
                f"Challenged for OTP verification (combined score {combined:.2f}, threshold ≥ {thresholds.challenge_threshold:.2f}). "
                f"ML probability {ml_p*100:.1f}%, rule score {r_s:.2f}. Key triggers: {rule_names}."
            )
        else:
            rule_names = ", ".join(r["name"] for r in triggered_rules[:3]) or "extreme ML fraud probability"
            explanation = (
                f"Blocked as high-risk fraud (combined score {combined:.2f}, threshold ≥ {thresholds.block_threshold:.2f}). "
                f"ML probability {ml_p*100:.1f}%, rule score {r_s:.2f}. Key triggers: {rule_names}."
            )

        return {
            "combined_risk_score": combined,
            "risk_level": risk_level,
            "decision": decision,
            "decision_explanation": explanation,
        }
