"""
ai_demand_forecasting/engines/demand_forecasting_engine.py
-----------------------------------------------------------
Demand Shortage Forecasting Model.

Design reference (AI_MODULE_DESIGN §3.1):
  Hybrid LSTM+MLP approach — implemented as GradientBoostingRegressor
  with 14-day rolling lag features (LSTM-proxy for sequential patterns)
  and cyclic temporal/exogenous features (MLP-proxy).

Shortage Formula:
  Sm = (Dpredicted + 1.96·σ) - Cg
  If Sm > 0 → shortage → trigger Standby Market Engine
"""

import numpy as np
import pandas as pd
import joblib, json, logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from sklearn.ensemble import GradientBoostingRegressor
from sklearn.preprocessing import StandardScaler
from sklearn.model_selection import TimeSeriesSplit
from sklearn.metrics import mean_absolute_error, mean_absolute_percentage_error

from ai_demand_forecasting.engines.feature_engineering import (
    build_daily_demand_series, demand_feature_columns,
    extract_demand_features, build_forecast_row, load_holiday_set,
)

log = logging.getLogger("govride.ai.demand")

_HERE    = Path(__file__).parent.parent
REGISTRY = _HERE / "model_registry"
MODEL_PATH  = REGISTRY / "demand_model.pkl"
SCALER_PATH = REGISTRY / "demand_scaler.pkl"
META_PATH   = REGISTRY / "demand_meta.json"
K_CONFIDENCE = 1.96


def train_demand_model(ministry_id: Optional[str] = None) -> dict:
    log.info("[DemandModel] Starting training...")
    REGISTRY.mkdir(parents=True, exist_ok=True)

    daily = build_daily_demand_series(ministry_id=ministry_id)
    # For training, use all days if less than 14, else use from 14th
    if len(daily) > 14:
        daily = daily.iloc[14:].reset_index(drop=True)
    else:
        daily = daily.reset_index(drop=True)

    X = extract_demand_features(daily)
    y = np.asarray(daily["trip_count"].values, dtype=np.float32)
    log.info(f"[DemandModel] Dataset: {len(y)} days × {X.shape[1]} features")

    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X)

    if len(X) >= 3:
        tscv   = TimeSeriesSplit(n_splits=min(5, len(X)-1))
        cv_maes, cv_mapes = [], []
        for fold, (tr, val) in enumerate(tscv.split(X_scaled)):
            m = GradientBoostingRegressor(
                n_estimators=300, max_depth=5, learning_rate=0.05,
                subsample=0.8, min_samples_leaf=3, random_state=42)
            # Cast slices to plain numpy arrays so sklearn and Pylance agree on types
            y_tr  = np.asarray(y[tr],  dtype=np.float32)
            y_val = np.asarray(y[val], dtype=np.float32)
            m.fit(X_scaled[tr], y_tr)
            preds = np.clip(m.predict(X_scaled[val]), 0, None)
            mae   = mean_absolute_error(y_val, preds)
            # avoid division by zero for zero-demand days
            nonzero = y_val > 0
            mape = float(mean_absolute_percentage_error(
                y_val[nonzero], preds[nonzero])) * 100 if nonzero.any() else 0.0
            cv_maes.append(mae)
            cv_mapes.append(mape)
            log.info(f"[DemandModel] Fold {fold+1}/{tscv.n_splits}  MAE={mae:.2f}  MAPE={mape:.1f}%")

        mean_mae  = float(np.mean(cv_maes))
        mean_mape = float(np.mean(cv_mapes))
        log.info(f"[DemandModel] CV Mean MAE={mean_mae:.2f}  MAPE={mean_mape:.1f}%")
    else:
        mean_mae = mean_mape = 0.0
        log.info("[DemandModel] Too few samples for CV, skipping cross-validation")

    model = GradientBoostingRegressor(
        n_estimators=400, max_depth=5, learning_rate=0.05,
        subsample=0.8, min_samples_leaf=3, random_state=42)
    model.fit(X_scaled, np.asarray(y, dtype=np.float32))

    residuals    = y - np.clip(model.predict(X_scaled), 0, None)
    residual_std = float(np.std(residuals))

    feat_cols    = demand_feature_columns()
    importances  = dict(zip(feat_cols, model.feature_importances_.tolist()))
    top_features = dict(sorted(importances.items(), key=lambda x: -x[1])[:5])

    joblib.dump(model,  MODEL_PATH)
    joblib.dump(scaler, SCALER_PATH)

    version = datetime.now().strftime("v%Y%m%d_%H%M")
    meta = {
        "model_version":   version,
        "trained_at":      datetime.now().isoformat(),
        "training_rows":   int(len(y)),
        "cv_mae":          mean_mae,
        "cv_mape":         round(mean_mape, 2),
        "residual_std":    residual_std,
        "k_confidence":    K_CONFIDENCE,
        "ministry_id":     ministry_id,
        "top_features":    top_features,
        "feature_columns": feat_cols,
    }
    META_PATH.write_text(json.dumps(meta, indent=2))
    log.info(f"[DemandModel] Done. MAE={mean_mae:.2f}, σ={residual_std:.2f}")
    return meta


class DemandForecaster:
    def __init__(self):
        self.model  = None
        self.scaler = None
        self.meta   = {}
        self.holidays = set()
        self._loaded  = False

    def load(self) -> bool:
        try:
            self.model    = joblib.load(MODEL_PATH)
            self.scaler   = joblib.load(SCALER_PATH)
            self.meta     = json.loads(META_PATH.read_text())
            self.holidays = load_holiday_set()
            self._loaded  = True
            log.info(f"[DemandModel] Loaded {self.meta.get('model_version')}  "
                     f"MAE={self.meta.get('cv_mae',0):.2f} trips/day")
            return True
        except FileNotFoundError:
            log.warning("[DemandModel] No trained model found.")
            return False

    def _recent_history(self, ref: date, ministry_id: Optional[str]) -> np.ndarray:
        try:
            daily = build_daily_demand_series(ministry_id=ministry_id)
            daily["date"] = pd.to_datetime(daily["date"])
            past = daily[daily["date"].dt.date <= ref].tail(30)
            # Cast to plain numpy array — pandas may return ExtensionArray
            return np.asarray(past["trip_count"].values, dtype=np.float32)
        except Exception:
            return np.zeros(30)

    def predict(self, forecast_days=7, government_fleet=100,
                reference_date=None, ministry_id=None) -> list[dict]:
        if not self._loaded:
            self.load()
        if not self._loaded:
            raise RuntimeError("Demand model not loaded — run POST /ai/train first.")
        # Explicit None guard so Pylance knows model and scaler are not None below
        if self.scaler is None or self.model is None:
            raise RuntimeError("Demand model not loaded — run POST /ai/train first.")

        ref  = reference_date or date.today()
        hist = self._recent_history(ref, ministry_id)
        σ    = self.meta.get("residual_std", 5.0)
        Cg   = government_fleet
        results, running = [], list(hist)

        for i in range(forecast_days):
            target     = ref + timedelta(days=i + 1)
            row        = build_forecast_row(target, pd.Series(running), holidays=self.holidays)
            row_scaled = self.scaler.transform(row.reshape(1, -1))
            Dpred      = float(np.clip(self.model.predict(row_scaled)[0], 0, None))
            lower      = max(0.0, Dpred - K_CONFIDENCE * σ)
            upper      = Dpred + K_CONFIDENCE * σ
            Sm         = max(0.0, upper - Cg)
            confidence = float(np.clip(1.0 - σ / max(Dpred, 1.0), 0.5, 0.99))

            results.append({
                "date": target, "predicted_demand": round(Dpred, 2),
                "lower_bound": round(lower, 2), "upper_bound": round(upper, 2),
                "shortage_magnitude": round(Sm, 2),
                "shortage_detected": Sm > 0,
                "private_vehicles_needed": int(np.ceil(Sm)) if Sm > 0 else 0,
                "confidence": round(confidence, 3),
            })
            running.append(Dpred)
        return results


_forecaster = None
def get_forecaster() -> DemandForecaster:
    global _forecaster
    if _forecaster is None:
        _forecaster = DemandForecaster()
        _forecaster.load()
    return _forecaster