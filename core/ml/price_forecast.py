"""Load the trained crop price models and estimate a harvest-time price range."""

from functools import lru_cache
from pathlib import Path

import joblib
import pandas as pd


MODEL_PATH = Path(__file__).resolve().parent / "models" / "crop_price_forecast.joblib"


def canonical_crop(name):
    value = (name or "").strip().casefold()
    if "rice" in value or "paddy" in value:
        return "rice"
    if "wheat" in value:
        return "wheat"
    if "potato" in value:
        return "potato"
    if "onion" in value:
        return "onion"
    if "tomato" in value:
        return "tomato"
    return value


def _resolve_supported_crop(name, supported):
    key = canonical_crop(name)
    if key in supported:
        return key
    normalized_key = "".join(character for character in key if character.isalnum())
    for supported_name in supported:
        normalized_supported = "".join(
            character for character in supported_name.casefold() if character.isalnum()
        )
        if normalized_supported == normalized_key:
            return supported_name
    return None


@lru_cache(maxsize=1)
def _load_bundle():
    if not MODEL_PATH.exists():
        return None
    return joblib.load(MODEL_PATH)


def is_crop_supported(crop):
    """Whether the trained bundle can return a forecast for this crop name."""
    bundle = _load_bundle()
    if not bundle:
        return False
    supported = bundle.get("supported_crops", set())
    return _resolve_supported_crop(crop, supported) is not None


def get_price_forecast(crop, harvest_date, state):
    """Return INR/quintal min/max predictions, or None when unsupported."""
    bundle = _load_bundle()
    if not bundle:
        return None
    crop_key = _resolve_supported_crop(crop, bundle.get("supported_crops", set()))
    if crop_key is None:
        return None

    date = pd.Timestamp(harvest_date)
    state_value = (state or "").strip().casefold()
    if state_value == "keralam":
        state_value = "kerala"

    row = pd.DataFrame([{
        "crop": crop_key,
        "state": state_value,
        "month": date.month,
        "year": date.year,
    }])
    predicted_min = float(bundle["min_model"].predict(row)[0])
    predicted_max = float(bundle["max_model"].predict(row)[0])
    errors = bundle.get("mae_by_crop", {}).get(crop_key, {})
    mae_min = float(errors.get("min", bundle["mae_min"]))
    mae_max = float(errors.get("max", bundle["mae_max"]))
    # Expand the model's min/max estimates by their held-out average error.
    # This is a caution range, not a statistical confidence interval.
    low = max(0.0, predicted_min - mae_min)
    high = max(low, predicted_max + mae_max)
    return {
        "min_price": round(low, 2),
        "max_price": round(high, 2),
        "unit": "INR/quintal",
        "model_date_range": bundle["date_range"],
        "mae_min": round(mae_min, 2),
        "mae_max": round(mae_max, 2),
    }


def get_monthly_price_trend(crop, year=2026, first_month=1, last_month=11):
    """Return monthly model estimates across trained states for the homepage chart."""
    bundle = _load_bundle()
    if not bundle:
        return None
    crop_key = _resolve_supported_crop(crop, bundle.get("supported_crops", set()))
    if crop_key is None:
        return None

    encoder = bundle["min_model"].named_steps["features"].named_transformers_["categorical"]
    states = list(encoder.categories_[1])
    rows = pd.DataFrame([
        {"crop": crop_key, "state": state, "month": month, "year": year}
        for month in range(first_month, last_month + 1)
        for state in states
    ])
    rows["predicted_min"] = bundle["min_model"].predict(rows)
    rows["predicted_max"] = bundle["max_model"].predict(rows)
    monthly = rows.groupby("month")[["predicted_min", "predicted_max"]].median()
    errors = bundle.get("mae_by_crop", {}).get(crop_key, {})
    mae_min = float(errors.get("min", bundle["mae_min"]))
    mae_max = float(errors.get("max", bundle["mae_max"]))

    points = []
    for month, estimate in monthly.iterrows():
        low = max(0.0, float(estimate["predicted_min"]) - mae_min)
        high = max(low, float(estimate["predicted_max"]) + mae_max)
        points.append({
            "date": f"{year}-{month:02d}-01",
            "price": round((low + high) / 2, 2),
            "low": round(low, 2),
            "high": round(high, 2),
        })
    return {
        "prices": points,
        "model_date_range": bundle["date_range"],
        "mae_min": round(mae_min, 2),
        "mae_max": round(mae_max, 2),
        "scope": "median estimate across states represented in the training data",
    }


def estimate_gross_sales(forecast, quantity_quintals):
    if not forecast:
        return None
    quantity = float(quantity_quintals)
    return {
        "min_total": round(forecast["min_price"] * quantity, 2),
        "max_total": round(forecast["max_price"] * quantity, 2),
    }
