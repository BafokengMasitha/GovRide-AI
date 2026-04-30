"""
ai_demand_forecasting/engines/feature_engineering.py
------------------------------------------------------
Transforms raw CSV data into ML-ready feature matrices for both models.
"""

import numpy as np
import pandas as pd
from pathlib import Path
from datetime import date, datetime
from typing import Optional
import logging

log = logging.getLogger("govride.ai.features")

VEHICLE_BASE_FUEL_L100: dict[str, float] = {
    "sedan":   8.0,
    "suv":    11.0,
    "4x4":    13.5,
    "minibus":14.0,
    "truck":  16.0,
}
DEFAULT_BASE_FUEL = 10.0
DEFAULT_ALPHA = 0.35
LSL_PER_LITRE = 12.5
SEQUENCE_WINDOW = 14

def _seed_dir() -> Path:
    candidates = [
        Path(__file__).parent.parent.parent.parent / "seed_data",
        Path(__file__).parent.parent.parent.parent.parent / "seed_data",
        Path("/app/seed_data"),
    ]
    for p in candidates:
        if p.exists():
            return p
    raise FileNotFoundError(f"Seed data not found. Checked: {candidates}")


# ══════════════════════════════════════════════════════════════════════════════
# DEMAND FORECASTING FEATURES
# ══════════════════════════════════════════════════════════════════════════════

def load_holiday_set() -> set[date]:
    try:
        df = pd.read_csv(_seed_dir() / "lesotho_calendar_events_2026.csv")
        holidays = set(pd.to_datetime(df["event_date"]).dt.date.tolist())
        log.info(f"[Features] Loaded {len(holidays)} Lesotho public holidays")
        return holidays
    except Exception as exc:
        log.warning(f"[Features] Could not load holidays: {exc}")
        return set()


def build_daily_demand_series(ministry_id: Optional[str] = None) -> pd.DataFrame:
    sd = _seed_dir()
    trips = pd.read_csv(sd / "trip_requests.csv", parse_dates=["trip_date"])
    holidays = load_holiday_set()

    if ministry_id:
        users = pd.read_csv(sd / "users.csv")
        ministry_users = set(users[users["ministry_id"] == ministry_id]["user_id"])
        trips = trips[trips["user_id"].isin(ministry_users)]

    trips["date"] = trips["trip_date"].dt.date
    daily = trips.groupby("date").size().reset_index(name="trip_count")
    daily["date"] = pd.to_datetime(daily["date"])
    daily = daily.sort_values("date").reset_index(drop=True)

    date_range = pd.date_range(daily["date"].min(), daily["date"].max(), freq="D")
    daily = daily.set_index("date").reindex(date_range, fill_value=0).reset_index()
    daily.rename(columns={"index": "date"}, inplace=True)

    daily["day_of_week"]    = daily["date"].dt.dayofweek
    daily["month"]          = daily["date"].dt.month
    daily["day"]            = daily["date"].dt.day
    daily["week_of_year"]   = daily["date"].dt.isocalendar().week.astype(int)
    daily["is_weekend"]     = (daily["day_of_week"] >= 5).astype(int)
    daily["is_month_end"]   = daily["date"].dt.is_month_end.astype(int)
    daily["is_quarter_end"] = daily["date"].dt.is_quarter_end.astype(int)

    daily["dow_sin"]   = np.sin(2 * np.pi * daily["day_of_week"] / 7)
    daily["dow_cos"]   = np.cos(2 * np.pi * daily["day_of_week"] / 7)
    daily["month_sin"] = np.sin(2 * np.pi * (daily["month"] - 1) / 12)
    daily["month_cos"] = np.cos(2 * np.pi * (daily["month"] - 1) / 12)

    holiday_dates = set(pd.to_datetime(list(holidays)))
    daily["is_holiday"] = daily["date"].isin(holiday_dates).astype(int)

    daily["vehicles_on_maintenance"] = 0  # default
    try:
        maint = pd.read_csv(sd / "maintenance_tasks.csv", parse_dates=["created_at"])
        maint = maint[maint["status"].isin(["open", "in_progress"])]
        maint["date"] = maint["created_at"].dt.date
        maint_daily = maint.groupby("date").size().reset_index(name="vehicles_on_maintenance")
        maint_daily["date"] = pd.to_datetime(maint_daily["date"])
        daily = daily.merge(maint_daily, on="date", how="left")
    except FileNotFoundError:
        log.warning("[Features] maintenance_tasks.csv not found — assuming no maintenance")
    daily["vehicles_on_maintenance"] = daily["vehicles_on_maintenance"].fillna(0)

    daily["lag_1"]  = daily["trip_count"].shift(1).fillna(0)
    daily["lag_7"]  = daily["trip_count"].shift(7).fillna(0)
    daily["lag_14"] = daily["trip_count"].shift(14).fillna(0)
    daily["rolling_7d_mean"]  = daily["trip_count"].shift(1).rolling(7,  min_periods=1).mean().fillna(0)
    daily["rolling_14d_mean"] = daily["trip_count"].shift(1).rolling(14, min_periods=1).mean().fillna(0)

    # Filter to days with data or at least some history
    if len(daily) > 14:
        daily = daily.iloc[14:].reset_index(drop=True)
    else:
        daily = daily.reset_index(drop=True)

    return daily


def demand_feature_columns() -> list[str]:
    return [
        "day_of_week", "month", "day", "week_of_year",
        "is_weekend", "is_holiday", "is_month_end", "is_quarter_end",
        "dow_sin", "dow_cos", "month_sin", "month_cos",
        "vehicles_on_maintenance",
        "lag_1", "lag_7", "lag_14",
        "rolling_7d_mean", "rolling_14d_mean",
    ]


def extract_demand_features(df: pd.DataFrame) -> np.ndarray:
    cols = demand_feature_columns()
    return df[cols].values.astype(np.float32)


def build_forecast_row(
    target_date: date,
    recent_history: pd.Series,
    vehicles_on_maintenance: int = 0,
    holidays: Optional[set] = None,
) -> np.ndarray:
    if holidays is None:
        holidays = set()

    d = pd.Timestamp(target_date)
    dow = d.dayofweek
    month = d.month

    # Cast to plain numpy array — pandas may return ExtensionArray
    hist = np.asarray(
        recent_history.values if hasattr(recent_history, "values") else recent_history,
        dtype=np.float32,
    )
    lag1  = float(hist[-1])  if len(hist) >= 1  else 0.0
    lag7  = float(hist[-7])  if len(hist) >= 7  else 0.0
    lag14 = float(hist[-14]) if len(hist) >= 14 else 0.0
    # np.mean on plain ndarray — no ExtensionArray ambiguity
    roll7  = float(np.mean(hist[-7:]))  if len(hist) >= 7  else float(np.mean(hist))
    roll14 = float(np.mean(hist[-14:])) if len(hist) >= 14 else float(np.mean(hist))

    row = np.array([
        dow,
        month,
        d.day,
        d.isocalendar()[1],
        int(dow >= 5),
        int(pd.Timestamp(target_date) in holidays),
        int(d.is_month_end),
        int(d.is_quarter_end),
        np.sin(2 * np.pi * dow / 7),
        np.cos(2 * np.pi * dow / 7),
        np.sin(2 * np.pi * (month - 1) / 12),
        np.cos(2 * np.pi * (month - 1) / 12),
        vehicles_on_maintenance,
        lag1, lag7, lag14,
        roll7, roll14,
    ], dtype=np.float32)
    return row


# ══════════════════════════════════════════════════════════════════════════════
# FUEL ANOMALY FEATURES
# ══════════════════════════════════════════════════════════════════════════════

def build_fuel_anomaly_dataset(alpha: float = DEFAULT_ALPHA) -> pd.DataFrame:
    sd = _seed_dir()
    billing = pd.read_csv(sd / "billing_records.csv")
    terrain = pd.read_csv(sd / "terrain_responses.csv")
    trips   = pd.read_csv(sd / "trip_requests.csv")

    df = billing.merge(
        terrain[["trip_id", "terrain_difficulty_score", "terrain_type",
                 "road_type", "elevation_gain_meters"]],
        on="trip_id", how="left"
    )
    df = df.merge(
        trips[["request_id", "terrain_difficulty_score"]].rename(
            columns={"request_id": "trip_id", "terrain_difficulty_score": "trip_tds"}
        ),
        on="trip_id", how="left"
    )

    df["terrain_difficulty_score"] = df["terrain_difficulty_score"].fillna(
        df["trip_tds"].fillna(0.3)
    )

    df["base_fuel_rate"] = df["vehicle_type"].map(VEHICLE_BASE_FUEL_L100).fillna(DEFAULT_BASE_FUEL)

    df["expected_fuel_litres"] = (
        df["distance_km"] *
        df["base_fuel_rate"] / 100.0 *
        (1.0 + alpha * df["terrain_difficulty_score"])
    )
    df["expected_fuel_lsl"] = df["expected_fuel_litres"] * LSL_PER_LITRE

    df["actual_fuel_lsl"] = df["trip_cost_lsl"]
    df["fuel_ratio"] = (df["actual_fuel_lsl"] / df["expected_fuel_lsl"].clip(lower=1.0))

    road_map = {"paved": 0, "gravel": 1, "dirt": 2, "offroad": 3}
    df["road_type_enc"] = df["road_type"].map(road_map).fillna(1)

    df["elevation_gain_norm"] = (
        df["elevation_gain_meters"].fillna(0) / 2000.0
    ).clip(0, 1)

    mean_rate = df["rate_per_km"].mean()
    df["rate_deviation"] = (df["rate_per_km"] - mean_rate) / df["rate_per_km"].std()

    feature_cols = anomaly_feature_columns()
    df = df.dropna(subset=feature_cols)
    log.info(f"[Features] Fuel anomaly dataset: {len(df)} rows")
    return df


def anomaly_feature_columns() -> list[str]:
    return [
        "distance_km",
        "terrain_difficulty_score",
        "base_fuel_rate",
        "expected_fuel_lsl",
        "actual_fuel_lsl",
        "fuel_ratio",
        "rate_per_km",
        "rate_deviation",
        "road_type_enc",
        "elevation_gain_norm",
    ]


def extract_anomaly_features(df: pd.DataFrame) -> np.ndarray:
    cols = anomaly_feature_columns()
    return df[cols].values.astype(np.float32)


def build_anomaly_row(
    distance_km:               float,
    terrain_difficulty_score:  float,
    vehicle_type:              str,
    trip_cost_lsl:             float,
    rate_per_km:               float,
    road_type:                 Optional[str] = None,
    elevation_gain_m:          Optional[float] = None,
    alpha:                     float = DEFAULT_ALPHA,
    fleet_mean_rate:           float = 4.55,
    fleet_rate_std:            float = 1.26,
) -> tuple[np.ndarray, dict]:
    base_rate  = VEHICLE_BASE_FUEL_L100.get(vehicle_type.lower(), DEFAULT_BASE_FUEL)
    exp_litres = distance_km * base_rate / 100.0 * (1.0 + alpha * terrain_difficulty_score)
    exp_lsl    = exp_litres * LSL_PER_LITRE

    road_map   = {"paved": 0, "gravel": 1, "dirt": 2, "offroad": 3}
    road_enc   = road_map.get((road_type or "gravel").lower(), 1)
    elev_norm  = min((elevation_gain_m or 0) / 2000.0, 1.0)
    fuel_ratio = trip_cost_lsl / max(exp_lsl, 1.0)
    rate_dev   = (rate_per_km - fleet_mean_rate) / max(fleet_rate_std, 0.01)

    row = np.array([
        distance_km, terrain_difficulty_score, base_rate,
        exp_lsl, trip_cost_lsl, fuel_ratio,
        rate_per_km, rate_dev, road_enc, elev_norm,
    ], dtype=np.float32)

    meta = {
        "base_fuel_rate":       base_rate,
        "expected_fuel_litres": exp_litres,
        "expected_fuel_lsl":    exp_lsl,
        "actual_fuel_lsl":      trip_cost_lsl,
        "fuel_ratio":           fuel_ratio,
        "alpha":                alpha,
    }
    return row, meta