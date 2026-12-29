"""The scam model: a probability for one payment, and the reasons behind it.

A model is one file that never changes. A policy names it by version and SHA-256.
"""

import hashlib
import json
import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

import numpy as np
import xgboost as xgb

from app.features import FEATURE_VERSION, NAMES
from app.models import Reason

log = logging.getLogger("app.scam_model")
FOLDER = Path(__file__).parent / "scam_models"
TIMEOUT_SECONDS = 0.05
PAUSE_SECONDS = 1.0
MOST_REASONS = 4
# A feature that raised the probability becomes a reason only if its sentence is also true.
SAYS = {
    "active_call": (Reason.ACTIVE_CALL, lambda v: v),
    "remote_access": (Reason.REMOTE_ACCESS, lambda v: v),
    "limit_raised": (Reason.LIMIT_RAISED, lambda v: v),
    "new_device": (Reason.NEW_DEVICE, lambda v: v),
    "pasted_account": (Reason.PASTED_ACCOUNT, lambda v: v),
    "name_mismatch": (Reason.NAME_MISMATCH, lambda v: v),
    "seconds_on_screen": (Reason.LONG_ON_SCREEN, lambda v: v >= 90),
    "first_payment_to_payee": (Reason.FIRST_PAYMENT_TO_PAYEE, lambda v: v),
    "amount_minor": (Reason.LARGE_AMOUNT, lambda v: v >= 500_000),
    "share_of_balance": (Reason.MOST_OF_BALANCE, lambda v: v >= 0.5),
    "amount_vs_usual": (Reason.UNUSUAL_AMOUNT, lambda v: v >= 5),
    "hours_from_usual": (Reason.UNUSUAL_HOUR, lambda v: v >= 6),
    "sent_count_1h": (Reason.MANY_PAYMENTS, lambda v: v >= 3),
    "receiver_age_days": (Reason.NEW_ACCOUNT, lambda v: v <= 90),
    "receiver_hold_minutes": (Reason.MONEY_MOVES_ON, lambda v: v <= 360),
}


class Score(NamedTuple):
    probability: float
    reasons: list[Reason]


def number(value) -> float:
    """How the model sees a feature. Unknown stays unknown."""
    if value is None:
        return math.nan
    return float(value == "SGD") if isinstance(value, str) else float(value)


class Model:
    def __init__(self, content: bytes) -> None:
        document = json.loads(content)
        if document["features"] != list(NAMES) or document["feature_version"] != FEATURE_VERSION:
            raise ValueError("the model was trained on other features")
        self.sha256 = hashlib.sha256(content).hexdigest()
        self.slope, self.intercept = document["slope"], document["intercept"]
        self.booster = xgb.Booster()
        self.booster.load_model(bytearray(json.dumps(document["booster"]).encode()))
        self.booster.set_param({"nthread": 1})

    def probabilities(self, rows: np.ndarray) -> np.ndarray:
        """Calibrated on reports, not on the truth. docs/models/scam.md says how well that works."""
        margin = self.booster.inplace_predict(rows, predict_type="margin").astype(float)
        return 1 / (1 + np.exp(-(self.slope * margin + self.intercept)))

    def contributions(self, rows: np.ndarray) -> np.ndarray:
        """SHAP values: how far each feature moved each score."""
        return self.booster.predict(xgb.DMatrix(rows, nthread=1), pred_contribs=True)[:, :-1]

    def score(self, features: dict, explain_from: float) -> Score:
        row = np.array([[number(features[name]) for name in NAMES]])
        probability = float(self.probabilities(row)[0])
        if probability < explain_from:
            return Score(probability, [])
        return Score(probability, reasons(features, self.contributions(row)[0]))


def reasons(features: dict, contributions: np.ndarray) -> list[Reason]:
    """The strongest true reasons, from a fixed list."""
    found = [
        SAYS[NAMES[i]][0]
        for i in np.argsort(-contributions, kind="stable")
        if contributions[i] > 0
        and NAMES[i] in SAYS
        and features[NAMES[i]] is not None
        and SAYS[NAMES[i]][1](features[NAMES[i]])
    ]
    return found[:MOST_REASONS] or [Reason.COMBINED_SIGNS]


class Scorer:
    """The API's side. It never raises: without a model there is no score, and little waiting."""

    def __init__(self, folder: Path = FOLDER, timeout: float = TIMEOUT_SECONDS) -> None:
        self.timeout = timeout
        self.models: dict[int, Model] = {}
        self.threads = ThreadPoolExecutor(4, "scam-model")
        self.paused_until = 0.0
        for path in folder.glob("*.json"):
            try:
                model = Model(path.read_bytes())
                # The first call is slow, and it shows whether the file really works.
                model.contributions(np.zeros((1, len(NAMES))))
                self.models[int(path.stem)] = model
            except Exception:
                log.exception("scam model %s cannot be used", path.name)

    def score(self, version: int, sha256: str, features: dict, explain_from: float) -> Score | None:
        model = self.models.get(version)
        if not model or model.sha256 != sha256 or time.monotonic() < self.paused_until:
            return None
        job = self.threads.submit(model.score, features, explain_from)
        try:
            return job.result(self.timeout)
        except TimeoutError:
            # Leaves the model alone for a moment, so waiting work cannot pile up.
            job.cancel()
            self.paused_until = time.monotonic() + PAUSE_SECONDS
            log.error("scam model is too slow")
        except Exception as error:
            # No pause: one odd payment must not switch the model off for all others.
            log.error("scam model failed: %s", type(error).__name__)
        return None
