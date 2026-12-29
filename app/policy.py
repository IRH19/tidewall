"""Turns features into an action, using rules and a policy table that are stored as data."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, NamedTuple, Self

import psycopg
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    model_validator,
)

from app.features import NAMES
from app.models import Action, Reason
from app.scam_model import Score

SEVERITY = list(Action)  # from ALLOW to BLOCK
Points = Annotated[StrictInt, Field(ge=0, le=100)]


class ScamBand(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class MuleBand(StrEnum):
    """Unknown until Phase 5 scores accounts. Only a person can confirm a mule."""

    UNKNOWN = "unknown"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CONFIRMED = "confirmed"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Condition(Strict):
    """Compares one feature with one value. There is no other way to express a rule."""

    feature: str
    op: Literal["eq", "gte", "lte"]
    value: StrictBool | StrictInt | StrictFloat | str

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.feature not in NAMES:
            raise ValueError(f"unknown feature {self.feature}")
        if self.op != "eq" and isinstance(self.value, bool | str):
            raise ValueError(f"{self.op} needs a number")
        return self

    def holds(self, features: dict) -> bool:
        """An unknown value never meets a condition."""
        actual = features[self.feature]
        if actual is None:
            return False
        if self.op == "eq":
            return actual == self.value
        return actual >= self.value if self.op == "gte" else actual <= self.value


class Rule(Strict):
    reason: Reason
    when: Annotated[list[Condition], Field(min_length=1)]
    points: Points
    # A hard rule: the action is at least this one, whatever the score.
    at_least: Action = Action.ALLOW


class Degraded(Strict):
    """Used when the history is missing: large payments are held at a lower score."""

    large_amount_minor: Annotated[StrictInt, Field(gt=0)]
    hold_from: Points


class ScamModel(Strict):
    """Which model file decides, and from which probabilities. Without it, the rules decide."""

    version: Annotated[StrictInt, Field(gt=0)]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    warn_from: Annotated[StrictFloat, Field(gt=0, lt=1)]
    hold_from: Annotated[StrictFloat, Field(gt=0, lt=1)]

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.warn_from > self.hold_from:
            raise ValueError("a hold needs at least the probability of a warning")
        return self


class Policy(Strict):
    rules: list[Rule]
    warn_from: Points
    hold_from: Points
    degraded: Degraded
    actions: dict[ScamBand, dict[MuleBand, Action]]
    model: ScamModel | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        if not self.warn_from <= self.degraded.hold_from <= self.hold_from:
            raise ValueError("thresholds must rise from warn to degraded hold to hold")
        if set(self.actions) != set(ScamBand) or any(
            set(row) != set(MuleBand) for row in self.actions.values()
        ):
            raise ValueError("the action table must cover every combination")
        for row in self.actions.values():
            for mule, action in row.items():
                if action == Action.BLOCK and mule != MuleBand.CONFIRMED:
                    raise ValueError("a score alone must never block a payment")
        return self


class Outcome(NamedTuple):
    score: int  # points of the rules, kept for comparison when the model decides
    action: Action
    reasons: list[Reason]


def band(value: float, warn_from: float, hold_from: float) -> ScamBand:
    if value >= hold_from:
        return ScamBand.HIGH
    return ScamBand.MEDIUM if value >= warn_from else ScamBand.LOW


def decide(
    policy: Policy, features: dict, mule: MuleBand, degraded: bool, scam: Score | None = None
) -> Outcome:
    """The same input always gives the same outcome, so a stored decision can be replayed.

    The model decides when it gave a score, otherwise the points do. Hard rules always count.
    """
    hits = [rule for rule in policy.rules if all(c.holds(features) for c in rule.when)]
    score = min(100, sum(rule.points for rule in hits))
    if scam:
        risk = band(scam.probability, policy.model.warn_from, policy.model.hold_from)
        hard = [rule.reason for rule in hits if rule.at_least != Action.ALLOW]
        found = [*hard, *scam.reasons]
    else:
        large = features["amount_minor"] >= policy.degraded.large_amount_minor
        limits = policy.degraded if degraded and large else policy
        risk = band(score, policy.warn_from, limits.hold_from)
        found = [rule.reason for rule in sorted(hits, key=lambda rule: -rule.points)]
    row = policy.actions[risk]
    action = max([row[mule], *(rule.at_least for rule in hits)], key=SEVERITY.index)
    reasons = list(dict.fromkeys(found))
    if mule == MuleBand.CONFIRMED:
        reasons.insert(0, Reason.CONFIRMED_MULE)
    elif row[mule] != row[MuleBand.UNKNOWN]:
        reasons.insert(0, Reason.RISKY_RECEIVER)
    return Outcome(score, action, reasons)


class Context(NamedTuple):
    version: int
    policy: Policy
    mule: MuleBand
    mule_updated_at: datetime | None


_parsed: dict[int, Policy] = {}


def load(cur: psycopg.Cursor, receiver_token: str) -> Context:
    """The policy in force and what is known about the receiver, in one round trip.

    A stored policy never changes, so each version is parsed once.
    """
    row = cur.execute(
        """
        SELECT p.version, CASE WHEN p.version <> ALL(%s) THEN p.document END AS document,
               m.band, m.updated_at
        FROM (SELECT version, document FROM policies WHERE effective_at <= now()
              ORDER BY effective_at DESC, version DESC LIMIT 1) p
        LEFT JOIN mule_risks m ON m.account_token = %s
        """,
        (list(_parsed), receiver_token),
    ).fetchone()
    if row["document"]:
        _parsed[row["version"]] = Policy.model_validate(row["document"])
    band = MuleBand(row["band"] or MuleBand.UNKNOWN)
    return Context(row["version"], _parsed[row["version"]], band, row["updated_at"])
