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


class Policy(Strict):
    rules: list[Rule]
    warn_from: Points
    hold_from: Points
    degraded: Degraded
    actions: dict[ScamBand, dict[MuleBand, Action]]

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
    score: int
    action: Action
    reasons: list[Reason]


def decide(policy: Policy, features: dict, mule: MuleBand, degraded: bool) -> Outcome:
    """The same input always gives the same outcome, so a stored decision can be replayed."""
    hits = [rule for rule in policy.rules if all(c.holds(features) for c in rule.when)]
    score = min(100, sum(rule.points for rule in hits))
    hold_from = policy.hold_from
    if degraded and features["amount_minor"] >= policy.degraded.large_amount_minor:
        hold_from = policy.degraded.hold_from
    band = ScamBand.LOW
    if score >= policy.warn_from:
        band = ScamBand.MEDIUM
    if score >= hold_from:
        band = ScamBand.HIGH
    action = max(
        [policy.actions[band][mule], *(rule.at_least for rule in hits)], key=SEVERITY.index
    )
    ordered = sorted(hits, key=lambda rule: -rule.points)
    reasons = list(dict.fromkeys(rule.reason for rule in ordered))
    if mule == MuleBand.CONFIRMED:
        reasons.insert(0, Reason.CONFIRMED_MULE)
    elif policy.actions[band][mule] != policy.actions[band][MuleBand.UNKNOWN]:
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
