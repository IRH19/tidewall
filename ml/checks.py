"""Looks for answers that leak into the simulated data, and measures simple baselines on it."""

import math
from pathlib import Path

import numpy as np
import polars as pl
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app.rules import score
from ml.dataset import SESSION

# These carry no meaning, so they must not predict anything.
MEANINGLESS = ["sender_digits", "receiver_digits", "order_in_day"]
# shortcut: a few simple columns for checking the data. Phase 3 builds the real shared features.
COLUMNS = [
    "amount_minor",
    "sender_balance_minor",
    "share_of_balance",
    "amount_against_usual",
    "round_amount",
    "hour",
    "first_payment",
    "receiver_payments_24h",
    "receiver_age_days",
    "sender_age_days",
    "receiver_is_person",
    "is_sgd",
    *SESSION,
]
ALERT_BUDGET = 0.005
# Above these, a result is a bug in the simulator until proven otherwise.
MAX_COLUMN_AUC = 0.90
MAX_AVERAGE_PRECISION = 0.80


def load(folder: Path) -> dict[str, pl.DataFrame]:
    return {
        f"{p.parent.name}/{p.stem}": pl.read_parquet(p) for p in sorted(folder.glob("*/*.parquet"))
    }


def app_payments(tables: dict[str, pl.DataFrame]) -> pl.DataFrame:
    """Transfers that customers made in the app, with columns that use only the past."""
    accounts = tables["visible/accounts"].select("account", "kind", "opened_at")
    local = pl.col("at").dt.convert_time_zone("Asia/Kuala_Lumpur")
    amount = pl.col("amount_minor")
    before = pl.int_range(pl.len()).over("sender")
    return (
        tables["visible/payments"]
        .sort("payment_id")
        .with_columns(
            first_payment=pl.int_range(pl.len()).over("sender", "receiver") == 0,
            amount_against_usual=amount
            / ((amount.cum_sum().over("sender") - amount) / before).fill_nan(None),
            receiver_payments_24h=pl.col("payment_id")
            .is_not_null()
            .cast(pl.Int64)
            .rolling_sum_by("at", window_size="24h", closed="left")
            .over("receiver")
            .fill_null(0),
            order_in_day=pl.int_range(pl.len()).over(local.dt.date()) % 97,
        )
        .filter(pl.col("channel") == "app")
        .join(accounts, left_on="receiver", right_on="account", how="left")
        .join(accounts, left_on="sender", right_on="account", how="left", suffix="_sender")
        .with_columns(
            share_of_balance=amount / pl.col("sender_balance_minor"),
            round_amount=amount % 1_000 == 0,
            hour=local.dt.hour() + local.dt.minute() / 60,
            receiver_age_days=(pl.col("at") - pl.col("opened_at")).dt.total_days(),
            sender_age_days=(pl.col("at") - pl.col("opened_at_sender")).dt.total_days(),
            receiver_is_person=pl.col("kind") == "person",
            is_sgd=pl.col("currency") == "SGD",
            sender_digits=pl.col("sender").str.slice(5).cast(pl.Int64),
            receiver_digits=pl.col("receiver").str.slice(5).cast(pl.Int64),
        )
        .drop("kind", "kind_sender")
        .join(tables["truth/payments"], on="payment_id", how="left")
        .join(tables["visible/reports"], on="payment_id", how="left")
    )


def numbers(rows: pl.DataFrame, columns: list[str]) -> np.ndarray:
    return rows.select(pl.col(columns).cast(pl.Float64).fill_null(0)).to_numpy()


def column_strength(rows: pl.DataFrame) -> dict[str, float]:
    """How well one column alone separates scams from honest payments. 0.5 is a coin toss."""
    rows = rows.filter(pl.col("kind") != "mule")
    scam = (rows["kind"] == "scam").to_numpy()
    names = COLUMNS + MEANINGLESS
    values = numbers(rows, names)
    auc = [roc_auc_score(scam, values[:, i]) for i in range(len(names))]
    return {name: max(a, 1 - a) for name, a in zip(names, auc, strict=True)}


def luck_limit(rows: pl.DataFrame) -> float:
    """The most a meaningless column may reach. Beyond four standard errors it is not luck.

    Scams share receivers, so the number of receivers counts and not the number of payments.
    """
    receivers = rows.filter(pl.col("kind") == "scam")["receiver"].n_unique()
    return 0.5 + 4 / math.sqrt(12 * receivers)


def rule_scores(rows: pl.DataFrame) -> np.ndarray:
    """The fixed rules of Phase 1, on the same payments."""
    names = {"first_payment_to_payee": "first_payment"}
    used = ["remote_access", "active_call", "first_payment_to_payee", "amount_minor"]
    columns = [rows[names.get(name, name)].to_list() for name in used]
    return np.array(
        [score(dict(zip(used, values, strict=True)))[0] for values in zip(*columns, strict=True)]
    )


def compress(values: np.ndarray) -> np.ndarray:
    return np.log1p(np.clip(values, 0, None))


def baselines(rows: pl.DataFrame, split: dict) -> tuple[pl.DataFrame, dict[str, np.ndarray]]:
    """Trains on what the bank knew when the training period ended, then scores the test period."""
    train = rows.filter(pl.col("at") < split["train_end"])
    test = rows.filter((pl.col("at") >= split["validation_end"]) & (pl.col("kind") != "mule"))
    known = (train["reported_at"] < split["train_end"]).fill_null(False).to_numpy()
    true = (train["kind"] == "scam").to_numpy()
    x, x_test = numbers(train, COLUMNS), numbers(test, COLUMNS)
    logistic = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1_000))
    trees = HistGradientBoostingClassifier(
        max_iter=150, learning_rate=0.05, early_stopping=False, random_state=0
    )
    scores = {
        "Fixed rules from Phase 1": rule_scores(test),
        "Logistic regression, late labels": logistic.fit(compress(x), known).predict_proba(
            compress(x_test)
        )[:, 1],
        "Boosted trees, late labels": trees.fit(x, known).predict_proba(x_test)[:, 1],
        "Boosted trees, perfect labels": trees.fit(x, true).predict_proba(x_test)[:, 1],
    }
    return test, scores


def recall_at_budget(test: pl.DataFrame, scores: np.ndarray, among: np.ndarray) -> float:
    """Share of `among` found when only the top 0.5% of payments may raise an alert."""
    # Ties are broken by payment order, which says nothing about the label.
    top = np.argsort(-scores, kind="stable")[: int(len(test) * ALERT_BUDGET)]
    alerted = np.zeros(len(test), dtype=bool)
    alerted[top] = True
    return float(alerted[among].mean()) if among.any() else float("nan")


def mule_accounts(tables: dict[str, pl.DataFrame], start, end) -> pl.DataFrame:
    """One row per person who received a transfer in the period, with simple totals."""
    payments = tables["visible/payments"].filter(pl.col("at").is_between(start, end, closed="left"))
    people = tables["visible/accounts"].filter(pl.col("kind") == "person")
    received = (
        payments.filter(pl.col("channel") == "app")
        .group_by(account="receiver")
        .agg(
            senders=pl.col("sender").n_unique(),
            received=pl.col("amount_minor").sum(),
            typical=pl.col("amount_minor").median(),
        )
    )
    sent = (
        payments.filter(pl.col("channel") == "app")
        .group_by(account="sender")
        .agg(sent=pl.col("amount_minor").sum(), receivers=pl.col("receiver").n_unique())
    )
    active = tables["truth/mules"].join(
        tables["truth/payments"]
        .filter(pl.col("kind") != "normal")
        .join(payments, on="payment_id")
        .unpivot(on=["sender", "receiver"], index="kind", value_name="account")
        .filter((pl.col("kind") == "mule") | (pl.col("variable") == "receiver"))
        .select("account")
        .unique(),
        on="account",
    )
    return (
        people.join(received, on="account")
        .join(sent, on="account", how="left")
        .with_columns(pl.col("sent", "receivers").fill_null(0))
        .with_columns(
            passed_on=pl.col("sent") / pl.col("received"),
            age_days=(pl.lit(end) - pl.col("opened_at")).dt.total_days(),
            mule=pl.col("account").is_in(active["account"].implode()),
        )
        .sort("account")
    )


MULE_COLUMNS = ["senders", "received", "typical", "sent", "receivers", "passed_on", "age_days"]


def mule_baseline(tables: dict[str, pl.DataFrame], split: dict) -> dict[str, float]:
    train = mule_accounts(tables, split["start"], split["train_end"])
    test = mule_accounts(tables, split["validation_end"], split["end"])
    trees = HistGradientBoostingClassifier(max_iter=100, early_stopping=False, random_state=0)
    trees.fit(numbers(train, MULE_COLUMNS), train["mule"].to_numpy())
    truth, values = test["mule"].to_numpy(), numbers(test, MULE_COLUMNS)
    return {
        "accounts": test.height,
        "mules": int(truth.sum()),
        "average_precision": average_precision_score(truth, trees.predict_proba(values)[:, 1]),
        **{
            f"auc {name}": max(a, 1 - a)
            for i, name in enumerate(MULE_COLUMNS)
            for a in [roc_auc_score(truth, values[:, i])]
        },
    }


def broken_rules(tables: dict[str, pl.DataFrame], manifest: dict, split: dict) -> list[str]:
    """Facts that must hold for any seed and size."""
    payments, truth = tables["visible/payments"], tables["truth/payments"]
    both = payments.join(truth, on="payment_id")
    accounts = tables["visible/accounts"]
    reports = tables["visible/reports"].join(payments, on="payment_id")
    opened = accounts.select("account", "opened_at")
    young = pl.concat(
        payments.join(opened, left_on=side, right_on="account").filter(
            pl.col("at") < pl.col("opened_at")
        )
        for side in ("sender", "receiver")
    )
    held_out = manifest["held_out"]["scams"] + manifest["held_out"]["mule_patterns"]
    early = both.filter(
        pl.col("scenario").is_in(held_out) & (pl.col("at") < split["validation_end"])
    )
    answers = {"kind", "scenario", "episode", "group", "pattern", "ring", "label"}
    seen = {
        column
        for name, table in tables.items()
        if name.startswith("visible/") and name != "visible/accounts"
        for column in table.columns
    }
    facts = {
        "a payment number is used twice": payments["payment_id"].is_duplicated().any(),
        "payments are not in time order": not payments["at"].is_sorted(),
        "an account number does not look fake": not accounts["account"]
        .str.contains(r"^FAKE-\d{10}$")
        .all(),
        "a payment spends more than the balance": (
            payments["amount_minor"] > payments["sender_balance_minor"]
        ).any(),
        "an amount is zero or negative": (payments["amount_minor"] <= 0).any(),
        "someone pays themselves": (payments["sender"] == payments["receiver"]).any(),
        "an account is used before it is open": young.height > 0,
        "a held-out attack appears before the test period": early.height > 0,
        "a report arrives before its payment": (reports["reported_at"] < reports["at"]).any(),
        "an answer column is visible": bool(seen & answers),
    }
    return [name for name, broken in facts.items() if broken]
