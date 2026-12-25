"""Low-latency ML inference service with XGBoost native booster and TreeSHAP explanations."""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import xgboost as xgb

from ml.preprocessing.features import FEATURE_COLUMNS

logger = logging.getLogger(__name__)


class FraudModelService:
    """Thread-safe ML model loader supporting hot reload and sub-millisecond inference."""

    def __init__(self, model_path: str, metadata_path: str) -> None:
        self.model_path = Path(model_path)
        self.metadata_path = Path(metadata_path)
        self._lock = threading.RLock()
        self.model: Any = None
        self.xgb_booster: xgb.Booster | None = None
        self.model_name: str = "unloaded"
        self.version: str = "unloaded"
        self.feature_columns: list[str] = list(FEATURE_COLUMNS)
        self.metadata: dict[str, Any] = {}
        self.loaded: bool = False

    def load(self) -> bool:
        with self._lock:
            if not self.model_path.exists():
                logger.warning("Model file not found at %s", self.model_path)
                self.loaded = False
                return False

            bundle = joblib.load(self.model_path)
            self.model = bundle["model"]
            self.model_name = bundle.get("model_name", "XGBoost")
            self.version = bundle.get("version", "v1")
            self.feature_columns = bundle.get("feature_columns", list(FEATURE_COLUMNS))

            if self.metadata_path.exists():
                with self.metadata_path.open("r", encoding="utf-8") as f:
                    self.metadata = json.load(f)
            else:
                self.metadata = {}

            # Load native XGBoost Booster for ultra-fast online prediction & exact TreeSHAP contribs
            booster_path = Path(self.metadata.get("xgb_booster_path", self.model_path.parent / "xgboost_booster.json"))
            self.xgb_booster = None
            if booster_path.exists():
                booster = xgb.Booster()
                booster.load_model(str(booster_path))
                self.xgb_booster = booster
            elif hasattr(self.model, "get_booster"):
                self.xgb_booster = self.model.get_booster()

            # Warm up inference path so first real request doesn't hit cold JIT/buffer overhead
            dummy = np.zeros((1, len(self.feature_columns)), dtype=np.float32)
            _ = self._predict_array(dummy)

            self.loaded = True
            logger.info("Loaded fraud model %s (version=%s, booster=%s)", self.model_name, self.version, self.xgb_booster is not None)
            return True

    def _predict_array(self, arr: np.ndarray) -> float:
        if self.xgb_booster is not None and self.model_name == "XGBoost":
            prob = self.xgb_booster.inplace_predict(arr)
            return float(np.clip(prob[0], 0.0, 1.0))
        prob = self.model.predict_proba(arr)[0, 1]
        return float(np.clip(prob, 0.0, 1.0))

    def predict_with_explanation(
        self,
        features: dict[str, float],
        top_k: int = 8,
    ) -> tuple[float, list[dict[str, Any]], float]:
        """Return (fraud_probability, top_contributing_features, inference_ms)."""
        t0 = time.perf_counter()
        with self._lock:
            if not self.loaded:
                raise RuntimeError("ML model is not loaded. Run ml/training/train_pipeline.py first.")

            vec = np.array(
                [[float(features.get(col, 0.0)) for col in self.feature_columns]],
                dtype=np.float32,
            )
            prob = self._predict_array(vec)

            contribs: list[dict[str, Any]] = []
            if self.xgb_booster is not None:
                dmat = xgb.DMatrix(vec, feature_names=self.feature_columns)
                raw_contribs = self.xgb_booster.predict(dmat, pred_contribs=True)[0][:-1]  # exclude bias term
                indexed = sorted(
                    enumerate(raw_contribs),
                    key=lambda item: abs(float(item[1])),
                    reverse=True,
                )[:top_k]
                for idx, val in indexed:
                    cval = float(val)
                    fname = self.feature_columns[idx]
                    contribs.append(
                        {
                            "feature": fname,
                            "value": round(float(features.get(fname, 0.0)), 4),
                            "contribution": round(cval, 4),
                            "direction": "increases_risk" if cval >= 0 else "decreases_risk",
                        }
                    )
            else:
                # Fallback to global feature importance magnitudes
                fi = self.metadata.get("feature_importance", [])[:top_k]
                for item in fi:
                    fname = item["feature"]
                    contribs.append(
                        {
                            "feature": fname,
                            "value": round(float(features.get(fname, 0.0)), 4),
                            "contribution": round(float(item["importance"]) * prob, 4),
                            "direction": "increases_risk" if prob >= 0.4 else "decreases_risk",
                        }
                    )

        inference_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return round(prob, 4), contribs, inference_ms

    def get_metadata(self) -> dict[str, Any]:
        with self._lock:
            return dict(self.metadata)

    def health(self) -> dict[str, Any]:
        with self._lock:
            return {
                "status": "healthy" if self.loaded else "unhealthy",
                "model_name": self.model_name,
                "version": self.version,
                "feature_count": len(self.feature_columns),
                "native_booster": self.xgb_booster is not None,
            }
