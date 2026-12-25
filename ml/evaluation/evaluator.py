"""Model evaluation utilities prioritizing fraud recall and PR-AUC on imbalanced data."""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)


def _downsample_curve(x: np.ndarray, y: np.ndarray, max_points: int = 60) -> list[dict[str, float]]:
    if len(x) <= max_points:
        idxs = np.arange(len(x))
    else:
        idxs = np.unique(np.linspace(0, len(x) - 1, max_points, dtype=int))
    return [{"x": round(float(x[i]), 4), "y": round(float(y[i]), 4)} for i in idxs]


def evaluate_predictions(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    threshold: float = 0.50,
) -> dict[str, Any]:
    """Compute classification, ranking, confusion matrix, and curve metrics."""
    y_pred = (y_prob >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()

    roc_auc = float(roc_auc_score(y_true, y_prob)) if len(np.unique(y_true)) > 1 else 0.0
    pr_auc = float(average_precision_score(y_true, y_prob)) if len(np.unique(y_true)) > 1 else 0.0

    fpr, tpr, _ = roc_curve(y_true, y_prob)
    prec_curve, rec_curve, _ = precision_recall_curve(y_true, y_prob)

    return {
        "threshold": round(float(threshold), 3),
        "accuracy": round(float(accuracy_score(y_true, y_pred)), 4),
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1_score": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "roc_auc": round(roc_auc, 4),
        "pr_auc": round(pr_auc, 4),
        "confusion_matrix": {
            "tn": int(tn),
            "fp": int(fp),
            "fn": int(fn),
            "tp": int(tp),
        },
        "roc_curve": _downsample_curve(fpr, tpr, max_points=50),
        "pr_curve": _downsample_curve(rec_curve[::-1], prec_curve[::-1], max_points=50),
    }


def find_optimal_f2_threshold(y_true: np.ndarray, y_prob: np.ndarray) -> float:
    """Select threshold maximizing F2-score (weighting recall 2x over precision for fraud)."""
    precision, recall, thresholds = precision_recall_curve(y_true, y_prob)
    best_t = 0.50
    best_f2 = -1.0
    for p, r, t in zip(precision[:-1], recall[:-1], thresholds):
        denom = (4.0 * p) + r
        if denom == 0:
            continue
        f2 = (5.0 * p * r) / denom
        if f2 > best_f2:
            best_f2 = f2
            best_t = float(t)
    return round(max(0.20, min(0.80, best_t)), 3)
