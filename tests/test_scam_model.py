"""The scam model: what it must reach, what it must never do, and what happens when it fails."""

import json
import re
import time
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from hypothesis import given
from hypothesis import strategies as st
from sklearn.metrics import average_precision_score

from app.features import NAMES, SESSION_FEATURES
from app.models import Action, Reason
from app.policy import MuleBand, Policy, decide
from app.scam_model import FOLDER, SAYS, Model, Score, Scorer, number, reasons
from ml import checks, policy
from ml.scam import RISKY_WHEN_HIGH, fit, known, matrix

POLICIES = [
    Policy.model_validate_json(path.read_text(encoding="utf-8"))
    for path in Path("migrations/policies").glob("*.json")
]
LIVE = max((p for p in POLICIES if p.model), key=lambda p: p.model.version)
CONTENT = (FOLDER / f"{LIVE.model.version}.json").read_bytes()
MODEL = Model(CONTENT)
GOLDEN = json.loads(Path("tests/golden_decisions.json").read_text(encoding="utf-8"))
SCAM = GOLDEN[1]["features"]
ASK = (LIVE.model.version, LIVE.model.sha256, SCAM, LIVE.model.warn_from)


@pytest.fixture(scope="module")
def unseen(rows, tables):
    """Another world: the model has seen none of these customers."""
    groups = tables["truth/customer_groups"]
    found = policy.with_decisions(rows.filter(pl.col("kind") != "mule")).join(
        groups, left_on="sender", right_on="account", how="left", maintain_order="left"
    )
    return found.with_columns(
        scam=pl.col("kind") == "scam", probability=pl.Series(MODEL.probabilities(matrix(found)))
    )


def test_every_policy_names_a_model_that_is_still_there():
    named = [p.model for p in POLICIES if p.model]
    assert named
    for model in named:
        assert Model((FOLDER / f"{model.version}.json").read_bytes()).sha256 == model.sha256


def test_minimum_results_on_unseen_customers(unseen):
    scam, probability = unseen["scam"].to_numpy(), unseen["probability"].to_numpy()
    assert average_precision_score(scam, probability) > 0.5
    found = checks.recall_at_budget(unseen, probability, scam)
    assert found > 0.6
    assert found > 2 * checks.recall_at_budget(unseen, unseen["score"].to_numpy(), scam)


def test_no_customer_group_is_treated_much_worse(unseen):
    warned = pl.col("probability") >= LIVE.model.warn_from
    groups = unseen.group_by("group").agg(
        pl.col("scam").sum().alias("scams"),
        warned.filter(pl.col("scam")).mean().alias("found"),
        warned.filter(~pl.col("scam")).mean().alias("honest"),
    )
    enough = groups.filter(pl.col("scams") >= 10)
    assert enough.height >= 4
    assert enough["found"].min() > 0.7
    assert enough["honest"].max() < 0.03


@pytest.mark.parametrize("name", sorted(RISKY_WHEN_HIGH))
def test_more_risk_never_lowers_the_score(unseen, name):
    values = matrix(unseen.sample(5_000, seed=1))
    low, high = values.copy(), values.copy()
    column = NAMES.index(name)
    low[:, column], high[:, column] = 0, 1
    assert (MODEL.probabilities(high) >= MODEL.probabilities(low)).all()


@pytest.mark.parametrize("golden", GOLDEN, ids=lambda g: g["story"])
def test_golden_decisions(golden):
    scam = MODEL.score(golden["features"], LIVE.model.warn_from)
    assert scam.probability == pytest.approx(golden["probability"], rel=1e-3, abs=1e-6)
    outcome = decide(LIVE, golden["features"], MuleBand.UNKNOWN, False, scam)
    assert (outcome.action, outcome.reasons) == (golden["action"], golden["reasons"])


def test_one_payment_gets_the_same_numbers_live_and_offline(unseen):
    some = unseen.sample(200, seed=2)
    live = [[number(row[name]) for name in NAMES] for row in some.iter_rows(named=True)]
    np.testing.assert_array_equal(np.array(live), matrix(some))


def test_training_uses_only_reports_that_had_arrived(rows, split):
    at = split["train_end"]
    labels = known(rows, at)
    assert labels.sum() == rows.filter(pl.col("reported_at") < at).height
    assert 0 < labels.sum() < rows["reported_at"].is_not_null().sum()


def test_training_twice_gives_the_same_file(rows, split):
    first, again = (fit(rows, split, {"n_estimators": 20}, "") for _ in range(2))
    assert first == again
    assert Model(first).slope > 0  # a higher score still means a higher probability


def test_a_reason_is_given_only_when_it_is_true():
    pushes = np.ones(len(NAMES))
    quiet = dict.fromkeys(NAMES) | SESSION_FEATURES | {"amount_minor": 100}
    assert reasons(quiet, pushes) == [Reason.COMBINED_SIGNS]
    assert reasons(quiet | {"active_call": True}, pushes) == [Reason.ACTIVE_CALL]
    assert reasons(quiet | {"active_call": True}, -pushes) == [Reason.COMBINED_SIGNS]
    assert set(SAYS) <= set(NAMES)


@given(st.floats(0, 1), st.sampled_from([b for b in MuleBand if b != MuleBand.CONFIRMED]))
def test_the_model_alone_never_blocks(probability, mule):
    outcome = decide(LIVE, SCAM, mule, False, Score(probability, []))
    assert outcome.action != Action.BLOCK


def test_hard_rules_count_even_when_the_model_sees_nothing():
    risky = SCAM | {"remote_access": True, "active_call": True}
    outcome = decide(LIVE, risky, MuleBand.UNKNOWN, False, Score(0.0, []))
    assert (outcome.action, outcome.reasons) == (Action.HOLD, [Reason.REMOTE_ACCESS])


def test_the_scorer_works_and_refuses_another_file():
    scorer = Scorer(timeout=5)
    assert scorer.score(*ASK).probability == pytest.approx(GOLDEN[1]["probability"], rel=1e-3)
    assert scorer.score(99, *ASK[1:]) is None
    assert scorer.score(ASK[0], "0" * 64, *ASK[2:]) is None


@pytest.mark.parametrize(
    "content",
    [
        b"",
        CONTENT[:50_000],
        re.sub(rb'"feature_version":\d+', b'"feature_version":999', CONTENT),
        CONTENT.replace(b'"amount_minor"', b'"something_else"'),
    ],
)
def test_a_broken_file_does_not_stop_the_api(tmp_path, content):
    (tmp_path / "1.json").write_bytes(content)
    assert Scorer(tmp_path).score(*ASK) is None


def test_one_odd_payment_does_not_switch_the_model_off():
    scorer = Scorer(timeout=5)
    odd = SCAM | {"amount_vs_usual": float("inf")}
    assert scorer.score(*ASK[:2], odd, ASK[3]) is None
    assert scorer.score(*ASK) is not None


@given(
    st.fixed_dictionaries(
        {name: st.none() | st.floats(0, 1e15) for name in NAMES if name != "currency"}
    )
)
def test_any_possible_payment_gets_a_probability(values):
    scam = MODEL.score(values | {"currency": "MYR"}, 0)
    assert 0 <= scam.probability <= 1
    assert scam.reasons


def test_a_slow_model_is_left_alone_for_a_moment(monkeypatch):
    scorer = Scorer(timeout=0.05)
    model = scorer.models[ASK[0]]
    monkeypatch.setattr(model, "score", lambda *_: time.sleep(0.3))
    started = time.monotonic()
    assert [scorer.score(*ASK) for _ in range(50)] == [None] * 50
    assert time.monotonic() - started < 0.25
    monkeypatch.undo()
    scorer.paused_until, scorer.timeout = 0, 5
    assert scorer.score(*ASK) is not None
