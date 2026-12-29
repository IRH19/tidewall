"""Measures a decision policy on past payments, and finds the thresholds that cost the least."""

import tomllib
from pathlib import Path
from typing import NamedTuple

import numpy as np
import polars as pl
from sklearn.linear_model import LogisticRegression

from app.features import NAMES
from app.policy import MuleBand, Policy, decide

POLICY_VERSION = 1
POLICY = Policy.model_validate_json(
    Path(f"migrations/policies/{POLICY_VERSION}.json").read_text(encoding="utf-8")
)
COSTS = tomllib.loads(Path("config/costs.toml").read_text(encoding="utf-8"))
STEP = 5
POINTS = range(STEP, 101, STEP)
# Round numbers that a person can read in the policy.
PROBABILITIES = (0.005, 0.01, 0.015, 0.02, 0.03, 0.05, 0.07, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.7)


class Cost(NamedTuple):
    """In ringgit, plus the shares of payments and scams that are interrupted."""

    warn_from: float
    hold_from: float
    lost: float
    friction: float
    analysts: float
    warned: float
    held: float
    scams_stopped: float
    scams_held: float

    @property
    def total(self) -> float:
        return self.lost + self.friction + self.analysts


def with_decisions(rows: pl.DataFrame) -> pl.DataFrame:
    """Adds the score and action that the live code gives to each payment."""
    outcomes = [
        decide(POLICY, features, MuleBand.UNKNOWN, degraded=False)
        for features in rows.select(NAMES).iter_rows(named=True)
    ]
    return rows.with_columns(
        score=pl.Series([o.score for o in outcomes], dtype=pl.Int64),
        action=pl.Series([o.action.value for o in outcomes], dtype=pl.String),
    )


def cost(
    rows: pl.DataFrame, scam: np.ndarray, warn_from: float, hold_from: float, score="score"
) -> Cost:
    """`score` names the column that the thresholds apply to."""
    # shortcut: thresholds only. The one hard rule changes too few payments to move them.
    ringgit = rows.select(
        pl.col("amount_minor")
        / 100
        * pl.when(pl.col("currency") == "SGD").then(COSTS["sgd_to_myr"]).otherwise(1)
    ).to_numpy()[:, 0]
    values = rows[score].to_numpy()
    held = values >= hold_from
    warned = (values >= warn_from) & ~held
    stopped = held * COSTS["hold_stops"] + warned * COSTS["warning_stops"]
    hours = held.sum() * COSTS["minutes_per_hold"] / 60
    return Cost(
        warn_from,
        hold_from,
        lost=(ringgit * scam * (1 - stopped)).sum(),
        friction=(warned & ~scam).sum() * COSTS["honest_warning"]
        + (held & ~scam).sum() * COSTS["honest_hold"],
        analysts=hours * COSTS["analyst_per_hour"],
        warned=warned.mean(),
        held=held.mean(),
        scams_stopped=(held | warned)[scam].mean(),
        scams_held=held[scam].mean(),
    )


def cheapest(rows: pl.DataFrame, scam: np.ndarray, score="score", steps=POINTS) -> Cost:
    pairs = ((w, h) for w in steps for h in steps if w <= h)
    return min((cost(rows, scam, w, h, score) for w, h in pairs), key=lambda c: c.total)


def rule_strength(rows: pl.DataFrame, scam: np.ndarray) -> list[tuple]:
    """Per rule: how often it applies, how often that is a scam, and a fitted weight in points."""
    hits = np.array(
        [
            [all(c.holds(features) for c in rule.when) for rule in POLICY.rules]
            for features in rows.select(NAMES).iter_rows(named=True)
        ]
    )
    scored = [i for i, rule in enumerate(POLICY.rules) if rule.points]
    fitted = np.zeros(len(POLICY.rules))
    fitted[scored] = LogisticRegression(max_iter=1_000).fit(hits[:, scored], scam).coef_[0]
    return [
        (rule, int(hit.sum()), float(scam[hit].mean()) if hit.any() else 0.0, weight * 20)
        for rule, hit, weight in zip(POLICY.rules, hits.T, fitted, strict=True)
    ]
