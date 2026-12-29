"""Trains the scam model and registers it in MLflow as a candidate.

Only what the bank knew counts: the choice of settings uses labels as they were at the end of the
training period, and the final model uses the reports that had arrived when validation ended. The
test period is never opened here.
"""

import argparse
import json
import os
import warnings
from datetime import datetime
from pathlib import Path

import lightgbm as lgb
import numpy as np
import polars as pl
import xgboost as xgb
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app.features import FEATURE_VERSION, NAMES
from app.scam_model import Model
from ml import checks, policy
from ml.dataset import FOLDER, commit

CANDIDATE = Path("data/models/scam-candidate.json")
TRACKING = Path("data/mlflow")
# A riskier value of these must never lower the score.
RISKY_WHEN_HIGH = {
    "active_call",
    "remote_access",
    "limit_raised",
    "name_mismatch",
    "pasted_account",
    "new_device",
    "share_of_balance",
}
DIRECTIONS = tuple(int(name in RISKY_WHEN_HIGH) for name in NAMES)
SHARED = {"learning_rate": 0.03, "n_estimators": 300, "reg_lambda": 10, "random_state": 0}
SHARED |= {"colsample_bytree": 0.6, "subsample": 0.8, "n_jobs": 8}
SHARED |= {"monotone_constraints": DIRECTIONS}
XGB = {"tree_method": "hist", "max_depth": 4, "min_child_weight": 5}
LGB = {"num_leaves": 15, "min_child_samples": 200, "subsample_freq": 1, "verbose": -1}
LGB |= {"deterministic": True, "force_row_wise": True}
SETTINGS = [
    *(
        ("xgboost", XGB | {"max_depth": d, "min_child_weight": w, "n_estimators": n})
        for d, w, n in [(3, 5, 300), (4, 5, 300), (5, 5, 300), (6, 5, 300), (6, 20, 300)]
        + [(4, 1, 600), (6, 5, 600), (8, 5, 300)]
    ),
    *(
        ("lightgbm", LGB | {"num_leaves": v, "min_child_samples": m, "n_estimators": n})
        for v, m, n in [(7, 200, 300), (15, 200, 300), (31, 200, 300), (31, 50, 300)]
        + [(63, 200, 300), (15, 200, 600), (31, 200, 600), (31, 500, 300)]
    ),
]


def matrix(rows: pl.DataFrame) -> np.ndarray:
    """The same numbers as `app.scam_model.number` gives for one payment."""
    return rows.select(
        (pl.col(name) == "SGD" if name == "currency" else pl.col(name))
        .cast(pl.Float64)
        .fill_null(float("nan"))
        for name in NAMES
    ).to_numpy()


def known(rows: pl.DataFrame, at: datetime) -> np.ndarray:
    """Which payments a customer had reported by then."""
    return (rows["reported_at"] < at).fill_null(False).to_numpy()


def periods(rows: pl.DataFrame, split: dict) -> tuple[pl.DataFrame, pl.DataFrame]:
    train = rows.filter(pl.col("at") < split["train_end"])
    later = pl.col("at").is_between(split["train_end"], split["validation_end"], closed="left")
    return train, rows.filter(later)


def trees(library: str, settings: dict):
    kind = xgb.XGBClassifier if library == "xgboost" else lgb.LGBMClassifier
    return kind(**SHARED | settings)


def logistic(train: np.ndarray, scam: np.ndarray, rows: np.ndarray) -> np.ndarray:
    """The simple baseline. Large values are compressed, and unknown ones count as zero."""

    def simple(values: np.ndarray) -> np.ndarray:
        return np.nan_to_num(np.log1p(np.clip(values, 0, None)))

    model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1_000))
    return model.fit(simple(train), scam).predict_proba(simple(rows))[:, 1]


def calibrate(margin: np.ndarray, scam: np.ndarray) -> tuple[float, float]:
    """Platt scaling: two numbers, because a few hundred scams cannot support more."""
    fitted = LogisticRegression(alpha=1e-6).fit(margin.reshape(-1, 1), scam)
    return float(fitted.coef_[0, 0]), float(fitted.intercept_[0])


def package(booster: xgb.Booster, slope: float, intercept: float, facts: dict) -> bytes:
    document = facts | {
        "features": list(NAMES),
        "feature_version": FEATURE_VERSION,
        "slope": slope,
        "intercept": intercept,
        "booster": json.loads(booster.save_raw("json")),
    }
    return (json.dumps(document, separators=(",", ":")) + "\n").encode()


def fit(rows: pl.DataFrame, split: dict, settings: dict, data_sha256: str) -> bytes:
    """Fits on the training period and calibrates on the validation period."""
    train, later = periods(rows, split)
    end = split["validation_end"]
    model = trees("xgboost", settings).fit(matrix(train), known(train, end))
    margin = model.predict(matrix(later), output_margin=True)
    facts = {"settings": settings, "data_sha256": data_sha256}
    return package(model.get_booster(), *calibrate(margin, known(later, end)), facts)


def thresholds(rows: pl.DataFrame, split: dict, model: Model) -> policy.Cost:
    """The cheapest probabilities to warn and hold from, on the reports of the validation period."""
    _, later = periods(rows, split)
    later = later.with_columns(probability=pl.Series(model.probabilities(matrix(later))))
    scam = known(later, split["validation_end"])
    return policy.cheapest(later, scam, "probability", policy.PROBABILITIES)


def compare(rows: pl.DataFrame, split: dict) -> list[tuple[str, dict, float, float]]:
    """Each option trained at the end of the training period and measured on what came after."""
    train, later = periods(rows, split)
    x, x_later = matrix(train), matrix(later)
    scam, scam_later = known(train, split["train_end"]), known(later, split["validation_end"])

    def measured(name: str, settings: dict, scores: np.ndarray) -> tuple:
        found = checks.recall_at_budget(later, scores, scam_later)
        return name, settings, float(average_precision_score(scam_later, scores)), found

    return [
        measured("rules", {}, later["score"].to_numpy()),
        measured("logistic regression", {}, logistic(x, scam, x_later)),
        *(
            measured(library, s, trees(library, s).fit(x, scam).predict_proba(x_later)[:, 1])
            for library, s in SETTINGS
        ),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=FOLDER)
    args = parser.parse_args()
    # Set before the import. Nothing about this project leaves the computer.
    os.environ |= {"MLFLOW_DISABLE_TELEMETRY": "true", "MLFLOW_DISABLE_AGENT_HINT": "1"}
    import mlflow

    warnings.filterwarnings("ignore", message="X does not have valid feature names")
    rows, manifest, split = checks.scored(args.data)

    TRACKING.mkdir(parents=True, exist_ok=True)
    mlflow.set_tracking_uri(f"sqlite:///{(TRACKING / 'mlflow.db').as_posix()}")
    if not mlflow.get_experiment_by_name("scam"):
        mlflow.create_experiment("scam", (TRACKING / "artifacts").resolve().as_uri())
    mlflow.set_experiment("scam")
    facts = {
        "commit": commit(),
        "data_sha256": manifest["files"]["visible/payments"]["sha256"],
        "data_commit": manifest["commit"],
    }
    options = compare(rows, split)
    for name, settings, precision, recall in options:
        with mlflow.start_run(run_name=name):
            mlflow.set_tags(facts)
            mlflow.log_params(settings)
            mlflow.log_metrics({"validation_pr_auc": precision, "validation_recall": recall})
        print(f"{name:20} PR-AUC {precision:.4f}  recall at budget {recall:.3f}  {settings}")

    # Only XGBoost is served, see docs/adr/0011-scam-model.md.
    best = max((o for o in options if o[0] == "xgboost"), key=lambda option: option[2])
    content = fit(rows, split, best[1], facts["data_sha256"])
    CANDIDATE.parent.mkdir(parents=True, exist_ok=True)
    CANDIDATE.write_bytes(content)
    limits = thresholds(rows, split, Model(content))
    client = mlflow.MlflowClient()
    with mlflow.start_run(run_name="candidate") as run:
        mlflow.set_tags(facts)
        mlflow.log_params(SHARED | best[1])
        mlflow.log_metrics({"validation_pr_auc": best[2], "validation_recall": best[3]})
        mlflow.log_metrics({"warn_from": limits.warn_from, "hold_from": limits.hold_from})
        mlflow.log_artifact(str(CANDIDATE))
    if not client.search_registered_models("name = 'scam'"):
        client.create_registered_model("scam")
    source = f"{run.info.artifact_uri}/{CANDIDATE.name}"
    version = client.create_model_version("scam", source, run.info.run_id).version
    client.set_registered_model_alias("scam", "candidate", version)
    print(f"Candidate: {CANDIDATE}, SHA-256 {Model(content).sha256}, MLflow version {version}")
    print(f"Cheapest on validation: warn from {limits.warn_from}, hold from {limits.hold_from}")


if __name__ == "__main__":
    main()
