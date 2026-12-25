"""End-to-end reproducible fraud ML training & model selection pipeline.

Steps performed:
  1. Load CSV dataset (or auto-generate synthetic UPI/Card dataset).
  2. Clean missing values and drop duplicate transaction_ids.
  3. Compute EDA summary & class imbalance diagnostics.
  4. Build strictly causal rolling behavioral features (no future leakage).
  5. Perform temporal train/test split (75% oldest train / 25% newest test).
  6. Apply class-weight / optional SMOTE imbalance handling strictly inside train fold.
  7. Train & compare Logistic Regression, Random Forest, and XGBoost.
  8. Select champion model primarily by PR-AUC (and recall-weighted F2 tiebreaker).
  9. Persist Joblib model artifact, XGBoost native booster (for ultra-fast online inference),
     and comprehensive metadata JSON for API & dashboard display.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.ensemble import RandomForestClassifier
from xgboost import XGBClassifier

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from ml.evaluation.evaluator import evaluate_predictions, find_optimal_f2_threshold
from ml.preprocessing.features import FEATURE_COLUMNS, build_causal_features_batch
from simulator.transaction_generator import generate_dataset, save_dataset_csv

DATA_DIR = ROOT_DIR / "ml" / "data"
SAVED_MODELS_DIR = ROOT_DIR / "ml" / "saved_models"


def clean_dataset(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Handle duplicates, missing values, and normalize schema."""
    raw_rows = len(df)
    missing_before = int(df.isna().sum().sum())

    required_cols = {"user_id", "amount", "timestamp", "is_fraud"}
    missing_req = required_cols - set(df.columns)
    if missing_req:
        raise ValueError(f"Dataset missing required columns: {sorted(missing_req)}")

    df = df.copy()
    if "transaction_id" not in df.columns:
        df["transaction_id"] = [f"TXN-CSV-{i:07d}" for i in range(len(df))]

    duplicates_removed = int(df.duplicated(subset=["transaction_id"]).sum())
    df = df.drop_duplicates(subset=["transaction_id"], keep="first")

    # Impute missing numeric & categorical defaults cleanly
    df["amount"] = pd.to_numeric(df["amount"], errors="coerce")
    df["amount"] = df["amount"].fillna(df["amount"].median() if df["amount"].notna().any() else 0.0)
    df["amount"] = df["amount"].clip(lower=0.0)
    df["is_fraud"] = pd.to_numeric(df["is_fraud"], errors="coerce").fillna(0).astype(int).clip(0, 1)

    for col, default in [
        ("city", "Mumbai"),
        ("device_id", "DEV-UNKNOWN"),
        ("merchant_category", "retail"),
        ("payment_method", "UPI"),
        ("transaction_status", "SUCCESS"),
        ("currency", "INR"),
        ("fraud_scenario", "unknown"),
    ]:
        if col not in df.columns:
            df[col] = default
        else:
            df[col] = df[col].fillna(default).astype(str)

    # Parse timestamps and drop rows with unparseable timestamps
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, errors="coerce")
    bad_ts = int(df["timestamp"].isna().sum())
    df = df.dropna(subset=["timestamp"]).copy()
    df["timestamp"] = df["timestamp"].dt.strftime("%Y-%m-%dT%H:%M:%S+00:00")

    stats = {
        "raw_rows": raw_rows,
        "clean_rows": int(len(df)),
        "duplicates_removed": duplicates_removed,
        "missing_values_handled": missing_before,
        "invalid_timestamps_dropped": bad_ts,
    }
    return df, stats


def compute_eda_summary(df: pd.DataFrame, cleaning_stats: dict[str, Any]) -> dict[str, Any]:
    total = len(df)
    fraud_count = int(df["is_fraud"].sum())
    legit_count = int(total - fraud_count)
    fraud_rate = round(fraud_count / max(total, 1), 4)

    scenario_counts = {}
    if "fraud_scenario" in df.columns:
        scenario_counts = (
            df[df["is_fraud"] == 1]["fraud_scenario"].value_counts().head(10).to_dict()
        )

    city_fraud = (
        df.groupby("city")["is_fraud"]
        .agg(["count", "sum"])
        .sort_values("sum", ascending=False)
        .head(8)
    )
    top_cities = [
        {"city": str(city), "total": int(row["count"]), "fraud": int(row["sum"])}
        for city, row in city_fraud.iterrows()
    ]

    method_dist = df["payment_method"].value_counts().to_dict()

    return {
        **cleaning_stats,
        "fraud_count": fraud_count,
        "legit_count": legit_count,
        "fraud_rate": fraud_rate,
        "imbalance_ratio": round(legit_count / max(fraud_count, 1), 2),
        "unique_users": int(df["user_id"].nunique()),
        "amount_stats": {
            "min": round(float(df["amount"].min()), 2),
            "median": round(float(df["amount"].median()), 2),
            "mean": round(float(df["amount"].mean()), 2),
            "p95": round(float(df["amount"].quantile(0.95)), 2),
            "max": round(float(df["amount"].max()), 2),
            "fraud_mean": round(float(df[df["is_fraud"] == 1]["amount"].mean()), 2) if fraud_count else 0.0,
            "legit_mean": round(float(df[df["is_fraud"] == 0]["amount"].mean()), 2) if legit_count else 0.0,
        },
        "scenario_distribution": {str(k): int(v) for k, v in scenario_counts.items()},
        "payment_method_distribution": {str(k): int(v) for k, v in method_dist.items()},
        "top_cities": top_cities,
    }


def extract_feature_importance(model_name: str, estimator: Any) -> list[dict[str, Any]]:
    if hasattr(estimator, "feature_importances_"):
        importances = np.asarray(estimator.feature_importances_, dtype=float)
    elif hasattr(estimator, "named_steps") and "clf" in estimator.named_steps:
        clf = estimator.named_steps["clf"]
        importances = np.abs(np.asarray(clf.coef_[0], dtype=float))
    else:
        importances = np.zeros(len(FEATURE_COLUMNS), dtype=float)

    total = importances.sum()
    if total > 0:
        importances = importances / total

    pairs = [
        {"feature": name, "importance": round(float(val), 5)}
        for name, val in zip(FEATURE_COLUMNS, importances)
    ]
    pairs.sort(key=lambda item: item["importance"], reverse=True)
    return pairs[:18]


def train_and_evaluate(
    dataset_path: Path | None = None,
    use_smote: bool = False,
    total_synthetic: int = 18000,
    output_dir: Path = SAVED_MODELS_DIR,
    random_state: int = 42,
) -> dict[str, Any]:
    """Run full ML training pipeline and save best model + evaluation metadata."""
    output_dir.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if dataset_path is None or not Path(dataset_path).exists():
        print(f"[ML] Generating synthetic dataset ({total_synthetic} events)...")
        synth = generate_dataset(total_events=total_synthetic, fraud_event_ratio=0.068, seed=random_state)
        dataset_path = save_dataset_csv(synth, DATA_DIR / "transactions.csv")
        # Also save a small sample dataset tracked in git for quick inspection/tests
        save_dataset_csv(synth[:500], DATA_DIR / "sample_transactions.csv")

    print(f"[ML] Loading dataset from {dataset_path}...")
    raw_df = pd.read_csv(dataset_path)
    df, cleaning_stats = clean_dataset(raw_df)
    eda_summary = compute_eda_summary(df, cleaning_stats)

    if df["is_fraud"].nunique() < 2:
        raise ValueError("Dataset must contain both legitimate (0) and fraud (1) labels.")

    print(f"[ML] Engineering strictly causal rolling features for {len(df)} transactions...")
    records = df.to_dict(orient="records")
    feature_rows, ordered_records = build_causal_features_batch(records)

    X_df = pd.DataFrame(feature_rows, columns=FEATURE_COLUMNS).astype(np.float32)
    y = np.array([int(r["is_fraud"]) for r in ordered_records], dtype=np.int32)

    # Temporal split: oldest 75% train, newest 25% test (prevents temporal leakage)
    split_idx = int(len(X_df) * 0.75)
    X_train_full = X_df.iloc[:split_idx].to_numpy(dtype=np.float32)
    y_train_full = y[:split_idx]
    X_test = X_df.iloc[split_idx:].to_numpy(dtype=np.float32)
    y_test = y[split_idx:]

    # Ensure test set has both classes (fallback to stratified split only for tiny custom CSVs)
    split_method = "temporal_75_25"
    if len(np.unique(y_test)) < 2 or len(np.unique(y_train_full)) < 2:
        from sklearn.model_selection import train_test_split
        X_train_full, X_test, y_train_full, y_test = train_test_split(
            X_df.to_numpy(dtype=np.float32), y, test_size=0.25, stratify=y, random_state=random_state
        )
        split_method = "stratified_75_25_fallback"

    imbalance_strategy = "class_weight / scale_pos_weight"
    X_train, y_train = X_train_full, y_train_full
    pos_count = int(y_train.sum())
    neg_count = int(len(y_train) - pos_count)
    scale_pos = float(neg_count / max(pos_count, 1))

    if use_smote and pos_count >= 6:
        from imblearn.over_sampling import SMOTE
        smote = SMOTE(sampling_strategy=0.30, random_state=random_state)
        X_train, y_train = smote.fit_resample(X_train_full, y_train_full)
        pos_s = int(y_train.sum())
        neg_s = int(len(y_train) - pos_s)
        scale_pos = float(neg_s / max(pos_s, 1))
        imbalance_strategy = "SMOTE (0.30 ratio) + train-only resampling"

    models: dict[str, Any] = {
        "Logistic Regression": Pipeline([
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(
                max_iter=1000,
                class_weight="balanced",
                C=0.5,
                random_state=random_state,
            )),
        ]),
        "Random Forest": RandomForestClassifier(
            n_estimators=180,
            max_depth=12,
            min_samples_leaf=4,
            class_weight="balanced_subsample",
            n_jobs=-1,
            random_state=random_state,
        ),
        "XGBoost": XGBClassifier(
            n_estimators=220,
            max_depth=5,
            learning_rate=0.06,
            subsample=0.85,
            colsample_bytree=0.85,
            min_child_weight=3,
            reg_lambda=2.0,
            scale_pos_weight=round(scale_pos, 3),
            eval_metric="aucpr",
            random_state=random_state,
            n_jobs=-1,
            tree_method="hist",
        ),
    }

    comparison: dict[str, dict[str, Any]] = {}
    trained_estimators: dict[str, Any] = {}
    feature_importances: dict[str, list[dict[str, Any]]] = {}

    for name, est in models.items():
        print(f"[ML] Training {name}...")
        est.fit(X_train, y_train)
        probs = est.predict_proba(X_test)[:, 1]
        opt_thresh = find_optimal_f2_threshold(y_test, probs)
        metrics = evaluate_predictions(y_test, probs, threshold=0.50)
        metrics["optimal_f2_threshold"] = opt_thresh
        metrics_opt = evaluate_predictions(y_test, probs, threshold=opt_thresh)
        metrics["at_optimal_threshold"] = {
            "threshold": opt_thresh,
            "precision": metrics_opt["precision"],
            "recall": metrics_opt["recall"],
            "f1_score": metrics_opt["f1_score"],
            "confusion_matrix": metrics_opt["confusion_matrix"],
        }
        comparison[name] = metrics
        trained_estimators[name] = est
        feature_importances[name] = extract_feature_importance(name, est)
        print(
            f"  -> {name}: PR-AUC={metrics['pr_auc']:.4f} ROC-AUC={metrics['roc_auc']:.4f} "
            f"Recall={metrics['recall']:.4f} Precision={metrics['precision']:.4f} F1={metrics['f1_score']:.4f}"
        )

    # Select best model prioritizing PR-AUC, then Recall
    best_name = max(
        comparison.keys(),
        key=lambda n: (comparison[n]["pr_auc"], comparison[n]["recall"], comparison[n]["roc_auc"]),
    )
    best_estimator = trained_estimators[best_name]
    best_metrics = comparison[best_name]
    version = f"v{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"

    model_bundle = {
        "model": best_estimator,
        "model_name": best_name,
        "version": version,
        "feature_columns": FEATURE_COLUMNS,
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }
    model_path = output_dir / "best_model.joblib"
    joblib.dump(model_bundle, model_path)

    # Save native XGBoost booster separately for sub-millisecond online inference + TreeSHAP
    xgb_booster_path = output_dir / "xgboost_booster.json"
    trained_estimators["XGBoost"].get_booster().save_model(str(xgb_booster_path))

    metadata = {
        "version": version,
        "selected_model": best_name,
        "trained_at": model_bundle["trained_at"],
        "split_method": split_method,
        "imbalance_strategy": imbalance_strategy,
        "train_samples": int(len(X_train_full)),
        "resampled_train_samples": int(len(X_train)),
        "test_samples": int(len(X_test)),
        "test_fraud_count": int(y_test.sum()),
        "feature_columns": FEATURE_COLUMNS,
        "recommended_challenge_threshold": 0.40,
        "recommended_block_threshold": 0.75,
        "model_path": str(model_path),
        "xgb_booster_path": str(xgb_booster_path),
        "metrics": best_metrics,
        "model_comparison": comparison,
        "feature_importance": feature_importances[best_name],
        "all_feature_importances": feature_importances,
        "eda": eda_summary,
        "dataset_source": str(dataset_path),
    }

    metadata_path = output_dir / "model_metadata.json"
    with metadata_path.open("w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)

    print(f"[ML] Best model selected: {best_name} (PR-AUC={best_metrics['pr_auc']:.4f})")
    print(f"[ML] Saved model -> {model_path}")
    print(f"[ML] Saved metadata -> {metadata_path}")
    return metadata


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Train Fraud Detection ML Models")
    parser.add_argument("--data", type=str, default=None, help="Path to CSV training dataset")
    parser.add_argument("--events", type=int, default=18000, help="Synthetic events if no CSV given")
    parser.add_argument("--smote", action="store_true", help="Apply SMOTE oversampling on training fold")
    parser.add_argument("--output-dir", type=str, default=str(SAVED_MODELS_DIR))
    args = parser.parse_args()

    train_and_evaluate(
        dataset_path=Path(args.data) if args.data else None,
        use_smote=args.smote,
        total_synthetic=args.events,
        output_dir=Path(args.output_dir),
    )
