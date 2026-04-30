"""
ai_demand_forecasting/engines/training_pipeline.py
---------------------------------------------------
Master training pipeline — trains both models from system data.

PATCH 2026-04-23:
  Before training, snapshot the live DB into the seed CSVs so the models
  learn from the latest system state — trips booked today, billing records
  filed yesterday, admin-confirmed anomaly labels. This closes the
  continuous-learning loop described in AI_MODULE_DESIGN §2.2.

Usage:
    python -m ai_demand_forecasting.engines.training_pipeline
    python -m ai_demand_forecasting.engines.training_pipeline --no-refresh
    python -m ai_demand_forecasting.engines.training_pipeline --model anomaly

Or via REST API:
    POST /ai/train  { "model": "both" }
"""

import logging
import sys
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

log = logging.getLogger("govride.ai.pipeline")

_SERVICES = Path(__file__).parent.parent.parent
if str(_SERVICES) not in sys.path:
    sys.path.insert(0, str(_SERVICES))


def train_demand(ministry_id: Optional[str] = None) -> dict:
    from ai_demand_forecasting.engines.demand_forecasting_engine import train_demand_model
    return train_demand_model(ministry_id=ministry_id)


def train_anomaly() -> dict:
    from ai_demand_forecasting.engines.fuel_anomaly_engine import train_anomaly_model
    return train_anomaly_model()


def run_pipeline(
    model: str = "both",
    ministry_id: Optional[str] = None,
    refresh_from_db: bool = True,
) -> dict:
    """
    Run the full AI training pipeline.

    Args:
      model: "demand" | "anomaly" | "both"
      ministry_id: optional ministry filter for the demand model
      refresh_from_db: if True (default), snapshot live DB → CSV before training.
        Disable for reproducible builds against fixed seed data.

    Returns a summary dict with metadata for each trained model.
    """
    started_at = datetime.now()
    log.info(f"[Pipeline] Starting AI training: model={model}, refresh_from_db={refresh_from_db}")

    results = {"started_at": started_at.isoformat(), "models": {}}

    # ── Step 0: Refresh training data from live DB ───────────────────────────
    if refresh_from_db:
        try:
            from ai_demand_forecasting.engines.db_data_loader import refresh_training_data
            refresh_summary = refresh_training_data()
            results["db_refresh"] = refresh_summary
            log.info(f"[Pipeline] DB refresh: {refresh_summary.get('status')} "
                     f"trips={refresh_summary.get('trips', 0)} "
                     f"billing={refresh_summary.get('billing', 0)} "
                     f"anomaly_feedback={refresh_summary.get('anomaly_feedback', 0)}")
        except Exception as exc:
            log.warning(f"[Pipeline] DB refresh failed, using existing CSVs: {exc}")
            results["db_refresh"] = {"status": "skipped", "error": str(exc)}
    else:
        results["db_refresh"] = {"status": "disabled"}

    # ── Step 1: Train the requested model(s) ─────────────────────────────────
    try:
        if model in ("demand", "both"):
            log.info("[Pipeline] Training demand forecasting model...")
            meta = train_demand(ministry_id=ministry_id)
            results["models"]["demand"] = {
                "status":       "completed",
                "version":      meta.get("model_version"),
                "mae":          meta.get("cv_mae"),
                "mape":         meta.get("cv_mape"),
                "rows":         meta.get("training_rows"),
                "top_features": meta.get("top_features"),
            }
            log.info(f"[Pipeline] Demand model trained: {meta.get('model_version')}")

        if model in ("anomaly", "both"):
            log.info("[Pipeline] Training fuel anomaly model...")
            meta = train_anomaly()
            results["models"]["anomaly"] = {
                "status":        "completed",
                "version":       meta.get("model_version"),
                "contamination": meta.get("contamination"),
                "alpha":         meta.get("alpha"),
                "rows":          meta.get("training_rows"),
            }
            log.info(f"[Pipeline] Anomaly model trained: {meta.get('model_version')}")

    except Exception as exc:
        log.error(f"[Pipeline] Training failed: {exc}", exc_info=True)
        results["error"]  = str(exc)
        results["status"] = "failed"
        return results

    elapsed = (datetime.now() - started_at).total_seconds()
    results["status"]           = "completed"
    results["elapsed_seconds"]  = round(elapsed, 1)
    log.info(f"[Pipeline] Pipeline complete in {elapsed:.1f}s")
    return results


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stdout,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%H:%M:%S",
    )

    import argparse
    parser = argparse.ArgumentParser(description="GovRide AI Training Pipeline")
    parser.add_argument("--model", default="both",
                        choices=["demand", "anomaly", "both"],
                        help="Which model(s) to train")
    parser.add_argument("--ministry", default=None, help="Optional ministry_id")
    parser.add_argument("--no-refresh", action="store_true",
                        help="Skip refreshing CSVs from DB before training")
    args = parser.parse_args()

    result = run_pipeline(
        model=args.model,
        ministry_id=args.ministry,
        refresh_from_db=not args.no_refresh,
    )
    import json
    print(json.dumps(result, indent=2, default=str))

    if result.get("status") == "failed":
        sys.exit(1)
