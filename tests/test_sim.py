import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from itertools import islice

import polars as pl
import pytest

from app.models import PaymentRequest
from app.sim.attacks import HELD_OUT_PATTERNS, HELD_OUT_SCAMS, PATTERNS, SCAMS
from app.sim.engine import Account, Engine, Pay, Truth
from app.sim.normal import HARD_NEGATIVES
from app.sim.world import DAY, FESTIVALS, World
from app.simulator import live, request
from ml import checks, report
from ml.dataset import build, splits

NORMAL = Truth("normal", "test")


@pytest.fixture(scope="module")
def world():
    return World(seed=3, people=1_200, days=120)


@pytest.fixture(scope="module")
def tables(world):
    return build(world)


@pytest.fixture(scope="module")
def split(world):
    return {name: datetime.fromtimestamp(at, UTC) for name, at in splits(world).items()}


@pytest.fixture(scope="module")
def rows(tables):
    return checks.app_payments(tables)


MANIFEST = {"held_out": {"scams": list(HELD_OUT_SCAMS), "mule_patterns": list(HELD_OUT_PATTERNS)}}


def person(number, balance=0, opened_at=0):
    return Account(f"FAKE-{number:010d}", "bank", "MYR", "person", "", opened_at, balance, "phone")


def test_the_engine_refuses_what_a_bank_would_refuse():
    rich, poor, unopened = person(1, 1_000), person(2), person(3, 500, opened_at=99)
    answers = []

    def story():
        yield 10
        for pay in (
            Pay(rich, rich, 1, NORMAL),
            Pay(rich, poor, 1_001, NORMAL),
            Pay(rich, poor, 0, NORMAL),
            Pay(rich, unopened, 1, NORMAL),
            Pay(unopened, poor, 1, NORMAL),
            Pay(rich, poor, 1_000, NORMAL),
        ):
            answers.append((yield pay))

    engine = Engine(0, 50)
    engine.spawn(0, story())
    done = list(engine.run())
    assert answers == [False] * 5 + [True]
    assert [(p.at, p.balance_before) for p in done] == [(10, 1_000)]
    assert (rich.balance, poor.balance) == (0, 1_000)


def test_nothing_happens_at_or_after_the_end():
    rich, poor = person(1, 1_000), person(2)

    def story(at):
        yield at
        yield Pay(rich, poor, 1, NORMAL)

    engine = Engine(0, 50)
    engine.spawn(0, story(49))
    engine.spawn(0, story(50))
    assert [p.at for p in engine.run()] == [49]


def test_the_data_keeps_its_promises(tables, split):
    assert checks.broken_rules(tables, MANIFEST, split) == []


def test_every_story_happens_and_held_out_attacks_only_in_the_test_period(tables, split):
    truth = tables["truth/payments"].join(tables["visible/payments"], on="payment_id")
    assert set(SCAMS) | set(PATTERNS) | set(HARD_NEGATIVES) <= set(truth["scenario"])
    before = set(truth.filter(pl.col("at") < split["validation_end"])["scenario"])
    attacks = set(SCAMS) | set(PATTERNS)
    assert before & attacks == attacks - set(HELD_OUT_SCAMS) - set(HELD_OUT_PATTERNS)


def test_labels_are_late_missing_and_sometimes_wrong(rows):
    scams = rows.filter(pl.col("kind") == "scam")
    assert 0.55 < scams["reported_at"].is_not_null().mean() < 0.85
    late = scams.filter((pl.col("reported_at") - pl.col("at")).dt.total_days() >= 3)
    assert late.height > 0.3 * scams.height
    assert rows.filter((pl.col("kind") == "normal") & pl.col("reported_at").is_not_null()).height


FINGERPRINT = """
from app.sim.world import FESTIVALS, World
from ml.dataset import build
tables = build(World(seed=%d, people=200, days=30))
print(sum(int(t.hash_rows(0).sum()) for t in tables.values()))
"""


def test_a_seed_always_gives_the_same_world():
    def start(seed, hash_seed):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed, "PYTHONPATH": "."}
        code = [sys.executable, "-c", FINGERPRINT % seed]
        return subprocess.Popen(code, env=env, stdout=subprocess.PIPE, text=True)

    runs = [start(1, "1"), start(1, "2"), start(2, "1")]
    first, again, other = [run.communicate()[0].strip() for run in runs]
    assert first and first == again != other


def test_columns_use_only_the_past(tables, rows, split):
    cut = split["train_end"]
    known = {**tables, "visible/payments": tables["visible/payments"].filter(pl.col("at") < cut)}
    columns = ["payment_id", *checks.COLUMNS]
    assert (
        checks.app_payments(known)
        .select(columns)
        .equals(rows.filter(pl.col("at") < cut).select(columns))
    )


def test_a_planted_leak_is_found(tables, rows, split):
    assert max(checks.column_strength(rows).values()) < checks.MAX_COLUMN_AUC
    leaky = rows.with_columns(amount_minor=(pl.col("kind") == "scam").cast(pl.Int64))
    assert checks.column_strength(leaky)["amount_minor"] == 1
    low_numbers = pl.when(pl.col("kind") == "scam").then(pl.col("receiver_digits") // 2)
    leaky = rows.with_columns(receiver_digits=low_numbers.otherwise(pl.col("receiver_digits")))
    assert checks.column_strength(leaky)["receiver_digits"] > checks.luck_limit(rows)

    first = tables["truth/payments"]["payment_id"][0]
    early = pl.when(pl.col("payment_id") == first).then(pl.lit("loan"))
    truth = tables["truth/payments"].with_columns(
        scenario=early.otherwise(pl.col("scenario")), label=pl.lit(1)
    )
    visible = tables["visible/reports"].with_columns(label=pl.lit(1))
    broken = {**tables, "truth/payments": truth, "visible/reports": visible}
    assert checks.broken_rules(broken, MANIFEST, split) == [
        "a held-out attack appears before the test period",
        "an answer column is visible",
    ]


def test_the_alert_budget_counts_only_the_top_scores():
    scores = pl.Series(range(1_000)).to_numpy()
    test = pl.DataFrame({"x": scores})
    assert checks.recall_at_budget(test, scores, scores >= 990) == 0.5


def test_the_report_is_written_from_the_files(tables, world, split, tmp_path):
    for name, table in tables.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        table.write_parquet(tmp_path / f"{name}.parquet")
    manifest = MANIFEST | {"seed": 3, "people": 1_200, "days": 120, "python": "", "polars": ""}
    manifest["split"] = {name: at.isoformat() for name, at in split.items()}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    reports, problems = report.describe(tmp_path, tmp_path / "out")
    assert problems == []
    assert "Checks: all passed" in reports["simulator-report.md"]
    assert "| MONEY_MOVES_ON |" in reports["policy-report.md"]
    assert len(list((tmp_path / "out").glob("*.png"))) == 4


def test_live_payments_fit_the_api_and_hide_the_truth():
    world = World(seed=1, people=200, days=30)
    shift = int(datetime.now(UTC).timestamp()) - world.start - 25 * DAY
    for payment in islice(live(world), 500):
        body = request(payment, shift)
        PaymentRequest.model_validate(body)
        assert payment.pay.truth.scenario not in json.dumps(body)


def test_salaries_come_once_a_month_and_gifts_come_at_festivals(tables):
    payments = tables["visible/payments"].join(tables["truth/payments"], on="payment_id")
    day = (pl.col("at") - payments["at"].min()).dt.total_days()
    salaries = payments.filter(pl.col("scenario").is_in(["payroll", "study_money_from_abroad"]))
    assert salaries.group_by("receiver", month=day // 30).len()["len"].max() == 1
    gifts = payments.filter(pl.col("scenario") == "festive_gifts").select(day=day)["day"]
    assert all(any(peak - 1 <= d <= peak + 8 for peak, _ in FESTIVALS) for d in gifts)
