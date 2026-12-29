"""The decision policy: rules as data, the action table, and what it must never do."""

import json
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from app.features import HISTORY_FEATURES, NAMES, SESSION_FEATURES
from app.models import Action, Reason
from app.policy import MuleBand, Policy, decide

DOCUMENT = json.loads(Path("migrations/policies/1.json").read_text(encoding="utf-8"))
POLICY = Policy.model_validate(DOCUMENT)
QUIET = dict.fromkeys(NAMES) | SESSION_FEATURES | {"amount_minor": 1_000, "share_of_balance": 0.1}
CALL_AND_SHARE = {"active_call": True, "share_of_balance": 0.5}


def outcome(changes=(), mule=MuleBand.UNKNOWN, degraded=False):
    return decide(POLICY, QUIET | dict(changes), mule, degraded)


@pytest.mark.parametrize(
    ("changes", "score", "action"),
    [
        ({}, 0, Action.ALLOW),
        ({**CALL_AND_SHARE, "share_of_balance": 0.499}, 25, Action.ALLOW),
        (CALL_AND_SHARE, 55, Action.ALLOW),
        ({**CALL_AND_SHARE, "name_mismatch": True}, 70, Action.WARN),
        ({**CALL_AND_SHARE, "limit_raised": True}, 85, Action.HOLD),
        ({"remote_access": True}, 30, Action.ALLOW),
        # The hard rule: 55 points alone would allow this payment.
        ({"remote_access": True, "active_call": True}, 55, Action.HOLD),
    ],
)
def test_actions(changes, score, action):
    assert outcome(changes)[:2] == (score, action)


def test_reasons_are_strongest_first_and_not_repeated():
    changes = {**CALL_AND_SHARE, "remote_access": True, "name_mismatch": True}
    assert outcome(changes).reasons == [
        Reason.REMOTE_ACCESS,
        Reason.MOST_OF_BALANCE,
        Reason.ACTIVE_CALL,
        Reason.NAME_MISMATCH,
    ]


def test_a_large_payment_is_held_sooner_without_history():
    large = {**CALL_AND_SHARE, "name_mismatch": True, "amount_minor": 500_000}
    assert outcome(large).action == Action.WARN
    assert outcome(large, degraded=True).action == Action.HOLD
    assert outcome({**large, "amount_minor": 499_999}, degraded=True).action == Action.WARN


def test_mule_risk_moves_the_action():
    assert outcome(mule=MuleBand.HIGH)[1:] == (Action.WARN, [Reason.RISKY_RECEIVER])
    assert outcome(mule=MuleBand.MEDIUM)[1:] == (Action.ALLOW, [])
    assert outcome(mule=MuleBand.CONFIRMED)[1:] == (Action.BLOCK, [Reason.CONFIRMED_MULE])


numbers = st.none() | st.floats(0, 1e9)


@given(
    st.fixed_dictionaries({name: numbers for name in NAMES if name not in SESSION_FEATURES}),
    st.sampled_from([band for band in MuleBand if band != MuleBand.CONFIRMED]),
    st.booleans(),
    st.booleans(),
)
def test_no_score_blocks_a_payment(values, mule, yes, degraded):
    values = {**values, **dict.fromkeys(SESSION_FEATURES, yes), "amount_minor": 10**9}
    assert decide(POLICY, values, mule, degraded).action != Action.BLOCK


def changed(path: list, value) -> dict:
    document = json.loads(json.dumps(DOCUMENT))
    inner = document
    for key in path[:-1]:
        inner = inner[key]
    inner[path[-1]] = value
    return document


@pytest.mark.parametrize(
    "document",
    [
        changed(["rules", 0, "when", 0, "op"], "eval"),
        changed(["rules", 0, "when", 0, "feature"], "__class__"),
        changed(["rules", 0, "when", 0, "op"], "gte"),
        changed(["rules", 0, "when"], []),
        changed(["rules", 0, "code"], "print()"),
        changed(["warn_from"], 90),
        changed(["actions", "high", "high"], "BLOCK"),
        changed(["actions", "low"], {"unknown": "ALLOW"}),
    ],
)
def test_a_bad_policy_is_refused(document):
    with pytest.raises(ValidationError):
        Policy.model_validate(document)


def test_rules_that_need_history_say_nothing_without_it():
    needs = {c.feature for rule in POLICY.rules for c in rule.when} & set(HISTORY_FEATURES)
    assert needs == {"amount_vs_usual", "receiver_hold_minutes"}
