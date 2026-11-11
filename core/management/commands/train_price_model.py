"""Train chronological XGBoost price-range models from mandi CSV datasets."""

import zipfile
from pathlib import Path
import re

import joblib
import numpy as np
import pandas as pd
from django.core.management.base import BaseCommand, CommandError
from sklearn.compose import ColumnTransformer
from sklearn.metrics import mean_absolute_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from xgboost import XGBRegressor

from core.ml.price_forecast import MODEL_PATH, canonical_crop


ALIASES = {
    "state": ("state",),
    "commodity": ("commodity", "crop"),
    "date": ("arrival_date", "price_date", "date"),
    "minimum": ("min_price", "min_x0020_price"),
    "maximum": ("max_price", "max_x0020_price"),
}
FEATURES = ["crop", "state", "month", "year"]
CATEGORICAL = ["crop", "state"]


def _column_map(columns):
    by_normalized_name = {
        re.sub(r"\s+", "_", str(name).strip().casefold()): name
        for name in columns
    }
    result = {}
    for target, choices in ALIASES.items():
        for choice in choices:
            if choice in by_normalized_name:
                result[target] = by_normalized_name[choice]
                break
    missing = set(ALIASES) - set(result)
    if missing:
        raise ValueError("missing required columns: " + ", ".join(sorted(missing)))
    return result


def _read_source(path, rows_per_file):
    path = Path(path)
    csv_source = None
    archive = None
    if path.suffix.casefold() == ".zip":
        archive = zipfile.ZipFile(path)
        csv_names = [name for name in archive.namelist() if name.casefold().endswith(".csv")]
        if not csv_names:
            archive.close()
            raise ValueError("ZIP contains no CSV file")
        csv_source = archive.open(csv_names[0])
    else:
        csv_source = path

    kept = []
    try:
        reader = pd.read_csv(csv_source, encoding="utf-8-sig", chunksize=100_000, low_memory=False)
        for chunk in reader:
            columns = _column_map(chunk.columns)
            frame = pd.DataFrame({key: chunk[col] for key, col in columns.items()})
            frame["date"] = pd.to_datetime(frame["date"], errors="coerce", format="mixed", dayfirst=False)
            frame["min_price"] = pd.to_numeric(frame["minimum"], errors="coerce")
            frame["max_price"] = pd.to_numeric(frame["maximum"], errors="coerce")
            frame["crop"] = frame["commodity"].map(canonical_crop)
            frame["state"] = frame["state"].astype(str).str.strip().str.casefold()
            frame.loc[frame["state"] == "keralam", "state"] = "kerala"
            frame["month"] = frame["date"].dt.month
            frame["year"] = frame["date"].dt.year
            frame = frame.dropna(subset=["date", "min_price", "max_price"])
            frame = frame[(frame["min_price"] >= 0) & (frame["max_price"] >= frame["min_price"])]
            if not frame.empty:
                kept.append(frame.sample(n=min(len(frame), 10_000), random_state=42))
    finally:
        if archive:
            archive.close()

    if not kept:
        raise ValueError("no valid price records found")
    result = pd.concat(kept, ignore_index=True)
    if len(result) > rows_per_file:
        result = result.sample(n=rows_per_file, random_state=42)
    return result[[*FEATURES, "date", "min_price", "max_price"]]


def _make_model(seed):
    encoder = ColumnTransformer([
        ("categorical", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL),
        ("numeric", "passthrough", ["month", "year"]),
    ])
    estimator = XGBRegressor(
        n_estimators=350,
        max_depth=8,
        learning_rate=0.045,
        subsample=0.85,
        colsample_bytree=0.9,
        reg_lambda=5.0,
        objective="reg:squarederror",
        tree_method="hist",
        n_jobs=-1,
        random_state=seed,
    )
    return Pipeline([("features", encoder), ("model", estimator)])


class Command(BaseCommand):
    help = "Train crop min/max price models. Pass one or more CSV or ZIP paths."

    def add_arguments(self, parser):
        parser.add_argument("files", nargs="+", help="Yearly CSV files or ZIP archives containing a CSV")
        parser.add_argument("--rows-per-file", type=int, default=250_000)

    def handle(self, *args, **options):
        frames = []
        for source in options["files"]:
            try:
                frame = _read_source(source, options["rows_per_file"])
            except Exception as exc:
                raise CommandError(f"Could not read {source}: {exc}") from exc
            self.stdout.write(f"Loaded {len(frame):,} sampled rows from {source}")
            frames.append(frame)

        data = pd.concat(frames, ignore_index=True).drop_duplicates()
        crop_counts = data["crop"].value_counts()
        supported = sorted(crop_counts[crop_counts >= 50].index.tolist())
        data = data[data["crop"].isin(supported)].sort_values("date")
        if len(data) < 500 or not supported:
            raise CommandError("Need at least 500 usable rows and one crop with 50 records.")

        cutoff = data["date"].max() - pd.Timedelta(days=90)
        train = data[data["date"] < cutoff]
        validation = data[data["date"] >= cutoff]
        if train.empty or validation.empty:
            raise CommandError("Need historical records spanning more than 90 days for a time-based validation.")

        metrics = {}
        metrics_by_crop = {}
        for target in ("min_price", "max_price"):
            model = _make_model(seed=17 if target == "min_price" else 29)
            model.fit(train[FEATURES], train[target])
            predictions = model.predict(validation[FEATURES])
            absolute_errors = np.abs(validation[target].to_numpy() - predictions)
            metrics[target] = float(mean_absolute_error(validation[target], predictions))
            crop_validation = validation[["crop"]].copy()
            crop_validation["absolute_error"] = absolute_errors
            metrics_by_crop[target] = crop_validation.groupby("crop")["absolute_error"].mean().to_dict()

        # Refit on all available history after the held-out recent-period evaluation.
        models = {}
        for target, seed in (("min_price", 17), ("max_price", 29)):
            models[target] = _make_model(seed=seed).fit(data[FEATURES], data[target])

        bundle = {
            "min_model": models["min_price"],
            "max_model": models["max_price"],
            "supported_crops": supported,
            "date_range": [data["date"].min().date().isoformat(), data["date"].max().date().isoformat()],
            "validation_cutoff": cutoff.date().isoformat(),
            "mae_min": round(metrics["min_price"], 2),
            "mae_max": round(metrics["max_price"], 2),
            "mae_by_crop": {
                crop: {
                    "min": round(metrics_by_crop["min_price"].get(crop, metrics["min_price"]), 2),
                    "max": round(metrics_by_crop["max_price"].get(crop, metrics["max_price"]), 2),
                }
                for crop in supported
            },
            "validation_rows": len(validation),
            "training_rows": len(train),
        }
        MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(bundle, MODEL_PATH)
        self.stdout.write(self.style.SUCCESS(
            f"Saved model to {MODEL_PATH}; crops={len(supported)}, "
            f"validation MAE min=INR {metrics['min_price']:.0f}/quintal, "
            f"max=INR {metrics['max_price']:.0f}/quintal, "
            f"validation rows={len(validation):,}"
        ))
