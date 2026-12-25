# Exploratory Data Analysis & Model Training Notebook Summary

This guide walks through reproducing the ML pipeline step by step:

1. **Generate or supply a labeled dataset** (`user_id`, `amount`, `timestamp`, `is_fraud`, plus optional `city`, `device_id`, `merchant_category`, `payment_method`, `transaction_status`):
   ```bash
   python simulator/transaction_generator.py --mode csv --events 20000 --fraud-rate 0.068 --output ml/data/transactions.csv
   ```
2. **Run preprocessing, EDA, causal feature engineering, temporal split, SMOTE, training, comparison, and artifact export**:
   ```bash
   python ml/training/train_pipeline.py --data ml/data/transactions.csv --smote
   ```
3. **Inspect generated artifacts**:
   - `ml/saved_models/best_model.joblib` — Joblib bundle containing champion estimator, feature schema, and version tag.
   - `ml/saved_models/xgboost_booster.json` — Native XGBoost Booster used for sub-millisecond `inplace_predict` and TreeSHAP (`pred_contribs=True`).
   - `ml/saved_models/model_metadata.json` — Complete EDA diagnostics, class imbalance ratio, model comparison table, ROC/PR curves, confusion matrix, and feature importances.

## Why Temporal Split + PR-AUC?

Random train/test splits leak future user behavior into training and artificially inflate fraud metrics. Sorting events by `(timestamp, transaction_id)` and holding out the **newest 25%** mirrors production deployment. Because fraud is rare (~6–8% here and <0.5% in real card networks), **PR-AUC** and **Recall** are far more informative than raw Accuracy.
