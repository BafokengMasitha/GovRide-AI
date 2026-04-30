"""
ai_demand_forecasting/engines/fuel_anomaly_engine.py
-----------------------------------------------------
Fuel Anomaly Detection Model.

Design reference (AI_MODULE_DESIGN §3.2):
  "This model utilizes Isolation Forests alongside a Statistical Z-Score baseline."

  Formula (Baseline Expected Consumption):
    Efuel = Distance × BaseRate × (1 + α·TerrainDifficultyScore)

  Formula (Anomaly Z-Score):
    Z = (ActualFuel - Efuel) / σ_historical
    If Z > 3 → anomaly flag.

  Isolation Forest isolates multivariate outliers:
    high fuel cost on flat road, or normal-looking individual values
    that are anomalous only in combination (e.g. short distance but
    extreme mountain terrain AND triple the expected fuel cost).

Retraining feedback:
  Admin labels (TRUE_ANOMALY / FALSE_POSITIVE) are written to the DB
  (ai_predictions table) and fed back into the next training cycle.
  The contamination parameter and terrain weight α are recalibrated.
"""

import numpy as np
import pandas as pd
import joblib
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional
from scipy import stats

from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

from ai_demand_forecasting.engines.feature_engineering import (
    build_fuel_anomaly_dataset,
    anomaly_feature_columns,
    extract_anomaly_features,
    build_anomaly_row,
    DEFAULT_ALPHA,
    LSL_PER_LITRE,
)

log = logging.getLogger("govride.ai.anomaly")

# ── Model registry paths ──────────────────────────────────────────────────────
_HERE    = Path(__file__).parent.parent
REGISTRY = _HERE / "model_registry"
MODEL_PATH  = REGISTRY / "anomaly_model.pkl"
SCALER_PATH = REGISTRY / "anomaly_scaler.pkl"
META_PATH   = REGISTRY / "anomaly_meta.json"

# Z-Score threshold (design doc: if Z > 3 → flag)
Z_THRESHOLD = 3.0
# Isolation Forest contamination estimate: ~2% of trips are anomalous
DEFAULT_CONTAMINATION = 0.02


# ══════════════════════════════════════════════════════════════════════════════
# TRAINING
# ══════════════════════════════════════════════════════════════════════════════

def _estimate_contamination(df: pd.DataFrame) -> float:
    """
    Estimate contamination rate from training data using Z-Score pre-screening.
    Rows with |Z| > 3 on fuel_ratio are treated as known anomalies.
    """
    # Cast to plain numpy array before passing to scipy/numpy functions
    # to avoid Pylance ExtensionArray type errors
    fuel_values = np.asarray(df["fuel_ratio"].fillna(df["fuel_ratio"].median()), dtype=np.float32)
    z = np.asarray(np.abs(stats.zscore(fuel_values)), dtype=np.float32)  # type: ignore[arg-type]
    flagged_frac = float((z > Z_THRESHOLD).mean())
    # Clamp to realistic range
    return float(np.clip(flagged_frac if flagged_frac > 0.001 else DEFAULT_CONTAMINATION,
                         0.01, 0.15))


def _fit_alpha(df: pd.DataFrame) -> float:
    """
    Learn terrain weight α by minimizing residual variance of fuel_ratio.
    Uses simple closed-form regression: α* = Cov(TDS, fuel_ratio) / Var(TDS)
    """
    # Cast both series to plain numpy arrays before passing to np.cov / np.var
    # Pylance cannot resolve pandas ExtensionArray as valid numpy array inputs
    tds   = np.asarray(df["terrain_difficulty_score"].values, dtype=np.float32)
    ratio = np.asarray(df["fuel_ratio"].values,               dtype=np.float32)
    cov = np.cov(tds, ratio)[0, 1]
    var = np.var(tds)
    if var < 1e-9:
        return DEFAULT_ALPHA
    alpha = float(np.clip(cov / var, 0.1, 1.0))
    log.info(f"[AnomalyModel] Learned α = {alpha:.4f}")
    return alpha


def train_anomaly_model() -> dict:
    """
    Train the fuel anomaly detection model.

    Steps:
      1. Build fuel anomaly feature dataset
      2. Learn terrain weight α
      3. Estimate contamination rate from Z-Score pre-screening
      4. Scale features
      5. Fit Isolation Forest
      6. Compute historical fuel_ratio statistics (for Z-Score at inference)
      7. Persist model, scaler, and metadata

    Returns metadata dict.
    """
    log.info("[AnomalyModel] Starting training...")
    REGISTRY.mkdir(parents=True, exist_ok=True)

    # ── 1. Build dataset ─────────────────────────────────────────────────────
    df = build_fuel_anomaly_dataset(alpha=DEFAULT_ALPHA)
    log.info(f"[AnomalyModel] Dataset: {len(df)} rows")

    # ── 2. Learn α ────────────────────────────────────────────────────────────
    alpha = _fit_alpha(df)

    # Recompute features with learned α
    df = build_fuel_anomaly_dataset(alpha=alpha)

    # ── 3. Contamination estimate ─────────────────────────────────────────────
    contamination = _estimate_contamination(df)
    log.info(f"[AnomalyModel] Contamination estimate: {contamination:.4f}")

    X = extract_anomaly_features(df)

    # ── 4. Scale ─────────────────────────────────────────────────────────────
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X)

    # ── 5. Fit Isolation Forest ───────────────────────────────────────────────
    model = IsolationForest(
        n_estimators=200,
        contamination=contamination,
        max_samples="auto",
        random_state=42,
        n_jobs=-1,
    )
    model.fit(X_scaled)

    # ── 6. Historical fuel_ratio stats (for Z-Score) ──────────────────────────
    fuel_ratio_mean = float(df["fuel_ratio"].mean())
    fuel_ratio_std  = float(df["fuel_ratio"].std())

    # Fleet mean/std for rate_per_km (used in live inference)
    fleet_mean_rate = float(df["rate_per_km"].mean())
    fleet_rate_std  = float(df["rate_per_km"].std())

    # ── 7. Persist ────────────────────────────────────────────────────────────
    joblib.dump(model,  MODEL_PATH)
    joblib.dump(scaler, SCALER_PATH)

    version = datetime.now().strftime("v%Y%m%d_%H%M")
    meta = {
        "model_version":     version,
        "trained_at":        datetime.now().isoformat(),
        "training_rows":     int(len(df)),
        "contamination":     contamination,
        "alpha":             alpha,
        "z_threshold":       Z_THRESHOLD,
        "fuel_ratio_mean":   fuel_ratio_mean,
        "fuel_ratio_std":    fuel_ratio_std,
        "fleet_mean_rate":   fleet_mean_rate,
        "fleet_rate_std":    fleet_rate_std,
        "feature_columns":   anomaly_feature_columns(),
    }
    META_PATH.write_text(json.dumps(meta, indent=2))

    log.info(f"[AnomalyModel] Training complete. contamination={contamination:.4f}, α={alpha:.4f}")
    return meta


# ══════════════════════════════════════════════════════════════════════════════
# INFERENCE
# ══════════════════════════════════════════════════════════════════════════════

class FuelAnomalyDetector:
    """
    Loaded, ready-to-use fuel anomaly detection engine.
    Call detect() for live per-trip anomaly scoring.
    """

    def __init__(self):
        self.model:  Optional[IsolationForest] = None
        self.scaler: Optional[StandardScaler]  = None
        self.meta:   dict = {}
        self._loaded = False

    def load(self) -> bool:
        try:
            self.model   = joblib.load(MODEL_PATH)
            self.scaler  = joblib.load(SCALER_PATH)
            self.meta    = json.loads(META_PATH.read_text())
            self._loaded = True
            log.info(f"[AnomalyModel] Loaded {self.meta.get('model_version')}, "
                     f"contamination={self.meta.get('contamination', 0):.4f}")
            return True
        except FileNotFoundError:
            log.warning("[AnomalyModel] No trained model found. Run train_anomaly_model() first.")
            return False
        except Exception as exc:
            log.error(f"[AnomalyModel] Load failed: {exc}")
            return False

    def detect(
        self,
        trip_id:                  str,
        vehicle_id:               str,
        vehicle_type:             str,
        distance_km:              float,
        terrain_difficulty_score: float,
        trip_cost_lsl:            float,
        rate_per_km:              float,
        road_type:                Optional[str] = None,
        elevation_gain_m:         Optional[float] = None,
    ) -> dict:
        """
        Score a single trip for fuel anomaly.

        Returns dict with anomaly_detected, anomaly_score, z_score,
        expected_fuel_lsl, actual_fuel_lsl, discrepancy_pct, severity, explanation.
        """
        if not self._loaded:
            self.load()
        if not self._loaded:
            raise RuntimeError("Anomaly model not loaded. Run training pipeline first.")
        # Explicit None guard so Pylance knows model and scaler are not None below
        if self.scaler is None or self.model is None:
            raise RuntimeError("Anomaly model not loaded. Run training pipeline first.")

        alpha           = self.meta.get("alpha", DEFAULT_ALPHA)
        ratio_mean      = self.meta.get("fuel_ratio_mean", 2.5)
        ratio_std       = self.meta.get("fuel_ratio_std",  0.5)
        fleet_mean_rate = self.meta.get("fleet_mean_rate", 4.55)
        fleet_rate_std  = self.meta.get("fleet_rate_std",  1.26)

        # Build feature row
        row, meta_info = build_anomaly_row(
            distance_km=distance_km,
            terrain_difficulty_score=terrain_difficulty_score,
            vehicle_type=vehicle_type,
            trip_cost_lsl=trip_cost_lsl,
            rate_per_km=rate_per_km,
            road_type=road_type,
            elevation_gain_m=elevation_gain_m,
            alpha=alpha,
            fleet_mean_rate=fleet_mean_rate,
            fleet_rate_std=fleet_rate_std,
        )

        row_scaled = self.scaler.transform(row.reshape(1, -1))

        # Isolation Forest: -1 = anomaly, 1 = normal; score_samples → negative avg depth
        if_pred  = int(self.model.predict(row_scaled)[0])           # -1 or 1
        if_score = float(-self.model.score_samples(row_scaled)[0])  # higher = more anomalous

        # Z-Score on fuel_ratio
        fuel_ratio = meta_info["fuel_ratio"]
        z_score    = float((fuel_ratio - ratio_mean) / max(ratio_std, 0.01))
        z_flagged  = abs(z_score) > self.meta.get("z_threshold", Z_THRESHOLD)

        # Combined decision: anomaly if IF says -1 OR Z > threshold
        anomaly_detected = (if_pred == -1) or z_flagged

        # Discrepancy %
        exp_lsl = meta_info["expected_fuel_lsl"]
        discrepancy_pct = ((trip_cost_lsl - exp_lsl) / max(exp_lsl, 1.0)) * 100

        # Severity
        if not anomaly_detected:
            severity = "none"
        elif abs(z_score) > 5 or discrepancy_pct > 100:
            severity = "severe"
        else:
            severity = "mild"

        # Human-readable explanation
        if not anomaly_detected:
            explanation = (
                f"Trip cost ({trip_cost_lsl:.0f} LSL) aligns with expected "
                f"({exp_lsl:.0f} LSL) for a {distance_km:.0f} km trip on "
                f"{'terrain score ' + str(round(terrain_difficulty_score, 2))} terrain."
            )
        else:
            explanation = (
                f"Anomaly detected: actual cost {trip_cost_lsl:.0f} LSL vs. "
                f"expected {exp_lsl:.0f} LSL ({discrepancy_pct:+.1f}%). "
                f"Z-score: {z_score:.2f}. Severity: {severity}. "
                f"Vehicle: {vehicle_type}, terrain difficulty: {terrain_difficulty_score:.2f}."
            )

        return {
            "trip_id":           trip_id,
            "vehicle_id":        vehicle_id,
            "anomaly_detected":  anomaly_detected,
            "anomaly_score":     round(if_score, 4),
            "z_score":           round(z_score, 4),
            "expected_fuel_lsl": round(exp_lsl, 2),
            "actual_fuel_lsl":   round(trip_cost_lsl, 2),
            "discrepancy_pct":   round(discrepancy_pct, 2),
            "severity":          severity,
            "label":             "unconfirmed",
            "explanation":       explanation,
            "checked_at":        datetime.now(),
            "model_version":     self.meta.get("model_version", "unknown"),
        }


# ── Module-level singleton ────────────────────────────────────────────────────
_detector: Optional[FuelAnomalyDetector] = None

def get_detector() -> FuelAnomalyDetector:
    global _detector
    if _detector is None:
        _detector = FuelAnomalyDetector()
        _detector.load()
    return _detector