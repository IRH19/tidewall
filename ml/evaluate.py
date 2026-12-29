"""Compares the scam model with the rules on the test period, and writes docs/models."""

import argparse
import json
import warnings
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import polars as pl
from sklearn.metrics import average_precision_score, precision_recall_curve

from app.features import HISTORY_FEATURES, NAMES, SESSION_FEATURES
from app.policy import MuleBand, Policy, decide
from app.scam_model import Model, Score
from app.sim.normal import HARD_NEGATIVES
from ml import checks, policy
from ml.dataset import FOLDER, commit
from ml.report import chart, percent, table
from ml.scam import DIRECTIONS, known, logistic, matrix, periods, trees

OUT = Path("docs/models")
POLICY_VERSION = 2
LIVE = Policy.model_validate_json(
    Path(f"migrations/policies/{POLICY_VERSION}.json").read_text(encoding="utf-8")
)
MODEL = Path(f"app/scam_models/{LIVE.model.version}.json")
RESAMPLES = 500
BUDGET = checks.ALERT_BUDGET
BUCKETS = (0, 0.005, 0.01, 0.03, 0.1, 0.3, 0.6, 1.0001)


def intervals(rows: pl.DataFrame, scam: np.ndarray, scores: dict) -> dict[str, tuple]:
    """95% bootstrap intervals of the PR-AUC. Customers are drawn, not payments, because one
    customer's payments resemble each other. All scores see the same draws."""
    customer = rows["sender"].rank("dense").to_numpy() - 1
    count, rng = int(customer.max()) + 1, np.random.default_rng(0)
    draws: dict[str, list[float]] = {name: [] for name in scores}
    for _ in range(RESAMPLES):
        weight = np.bincount(rng.integers(0, count, count), minlength=count)[customer]
        keep = weight > 0
        for name, values in scores.items():
            draws[name].append(
                average_precision_score(scam[keep], values[keep], sample_weight=weight[keep])
            )
    return {name: tuple(np.quantile(found, (0.025, 0.975))) for name, found in draws.items()}


def at_budget(rows: pl.DataFrame, scam: np.ndarray, scores: np.ndarray, value: np.ndarray) -> tuple:
    """What the top 0.5% of payments contain: scams, scam money, false alarms per scam."""
    top = np.argsort(-scores, kind="stable")[: int(len(rows) * BUDGET)]
    caught = scam[top].sum()
    unseen = rows["held_out"].to_numpy()
    recall = [checks.recall_at_budget(rows, scores, group) for group in (scam & ~unseen, unseen)]
    return (
        percent(caught / scam.sum()),
        *(percent(r) for r in recall),
        percent(value[top][scam[top]].sum() / value[scam].sum()),
        f"{(len(top) - caught) / caught:.1f}" if caught else "none caught",
    )


def slices(rows: pl.DataFrame) -> dict[str, pl.Expr]:
    age, amount = pl.col("receiver_age_days"), pl.col("ringgit")
    own = pl.col("sender_age_days")

    def bands(value: pl.Expr, *limits: tuple[float, str], last: str) -> pl.Expr:
        found = pl.when(value.is_null()).then(pl.lit("unknown"))
        for limit, name in limits:
            found = found.when(value < limit).then(pl.lit(name))
        return found.otherwise(pl.lit(last))

    return {
        "Amount, RM": bands(
            amount,
            (100, "a: below 100"),
            (1_000, "b: 100 to 1,000"),
            (5_000, "c: 1,000 to 5,000"),
            last="d: 5,000 and more",
        ),
        "Age of the receiving account": bands(
            age,
            (30, "a: below 30 days"),
            (90, "b: 30 to 90 days"),
            (365, "c: 90 to 365 days"),
            last="d: a year and more",
        ),
        "Age of the customer's account": bands(
            own,
            (90, "a: below 90 days"),
            (365, "b: 90 to 365 days"),
            last="c: a year and more",
        ),
        "Customer group": pl.col("group").fill_null("not a person"),
    }


def evaluate(data: Path, model_path: Path, out: Path) -> str:
    rows, manifest, split = checks.scored(data)
    groups = checks.load(data)["truth/customer_groups"]
    content = model_path.read_bytes()
    model, settings = Model(content), json.loads(content)["settings"]
    same_data = (
        json.loads(content)["data_sha256"] == manifest["files"]["visible/payments"]["sha256"]
    )
    test = (
        rows.filter((pl.col("at") >= split["validation_end"]) & (pl.col("kind") != "mule"))
        .join(groups, left_on="sender", right_on="account", how="left", maintain_order="left")
        .with_columns(
            held_out=pl.col("scenario").is_in(manifest["held_out"]["scams"]),
            ringgit=pl.col("amount_minor")
            / 100
            * pl.when(pl.col("currency") == "SGD").then(policy.COSTS["sgd_to_myr"]).otherwise(1),
        )
    )
    scam, value = (test["kind"] == "scam").to_numpy(), test["ringgit"].to_numpy()
    x = matrix(test)
    probability = model.probabilities(x)

    # The same settings and labels as the model, without some of the features.
    train, _ = periods(rows, split)
    x_train, labels = matrix(train), known(train, split["validation_end"])

    def without(names) -> np.ndarray:
        keep = [i for i, name in enumerate(NAMES) if name not in names]
        smaller = settings | {"monotone_constraints": tuple(DIRECTIONS[i] for i in keep)}
        fitted = trees("xgboost", smaller).fit(x_train[:, keep], labels)
        return fitted.predict_proba(x[:, keep])[:, 1]

    scores = {
        "Rules only": test["score"].to_numpy().astype(float),
        "Logistic regression": logistic(x_train, labels, x),
        "Scam model": probability,
    }
    ablation = {
        "Scam model, without session features": without(SESSION_FEATURES),
        "Scam model, without account history": without(HISTORY_FEATURES),
    }
    ranges = intervals(test, scam, scores | ablation)
    strength = [
        (
            name,
            float(average_precision_score(scam, values)),
            "{:.3f} to {:.3f}".format(*ranges[name]),
            *at_budget(test, scam, values, value),
        )
        for name, values in (scores | ablation).items()
    ]

    decided = [
        decide(LIVE, features, MuleBand.UNKNOWN, False, Score(p, [])).action.value
        for features, p in zip(
            test.select(NAMES).iter_rows(named=True), probability.tolist(), strict=True
        )
    ]
    test = test.with_columns(probability=pl.Series(probability), decided=pl.Series(decided))
    actions = {"Rules only": "action", "Scam model": "decided"}

    def outcome(name: str, column: str) -> tuple:
        stopped = (test[column] != "ALLOW").to_numpy()
        held = (test[column] == "HOLD").to_numpy()
        caught = (stopped & scam).sum()
        return (
            name,
            percent(stopped.mean()),
            percent(held.mean()),
            percent(caught / scam.sum()),
            percent((held & scam).sum() / scam.sum()),
            percent(value[stopped & scam].sum() / value[scam].sum()),
            f"{(stopped & ~scam).sum() / caught:.1f}",
        )

    limits = {
        "Rules only": (policy.POLICY.warn_from, policy.POLICY.hold_from, "score"),
        "Scam model": (LIVE.model.warn_from, LIVE.model.hold_from, "probability"),
    }
    costs = [
        ("No interruptions", policy.cost(test, scam, 101, 101)),
        *((name, policy.cost(test, scam, w, h, column)) for name, (w, h, column) in limits.items()),
    ]

    precision, recall, _ = precision_recall_curve(scam, probability)
    rule_precision, rule_recall, _ = precision_recall_curve(scam, scores["Rules only"])
    chart(
        "scam-precision-recall",
        "Precision and recall on the test period",
        "Share of scams found (%)",
        "Share of alerts that are scams",
        {
            # The last point of a curve is a convention, not a threshold.
            "Scam model": (100 * recall[:-1], precision[:-1]),
            "Rules only": (100 * rule_recall[:-1], rule_precision[:-1]),
        },
        out,
        xlim=(0, 100),
        ylim=(0, 1),
    )
    reported = known(test, split["end"])
    bucket = np.digitize(probability, BUCKETS)
    calibration = [
        (
            f"{percent(BUCKETS[b - 1])} to {percent(min(BUCKETS[b], 1))}",
            int((bucket == b).sum()),
            percent(probability[bucket == b].mean()),
            percent(reported[bucket == b].mean()),
            percent(scam[bucket == b].mean()),
        )
        for b in range(1, len(BUCKETS))
        if (bucket == b).any()
    ]
    predicted = [100 * probability[bucket == b].mean() for b in np.unique(bucket)]
    chart(
        "scam-reliability",
        "What the model predicted, and what happened",
        "Predicted probability (%)",
        "Share of payments",
        {
            "Really scams": (predicted, [scam[bucket == b].mean() for b in np.unique(bucket)]),
            "Reported as scams": (
                predicted,
                [reported[bucket == b].mean() for b in np.unique(bucket)],
            ),
        },
        out,
        reference=((0, 100), (0, 1)),
        marker="o",
        xlim=(0, 100),
        ylim=(0, 1),
    )

    is_scam = pl.col("kind") == "scam"
    compared = [(pl.col(column) != "ALLOW").mean().alias(name) for name, column in actions.items()]
    by_scenario = test.group_by("kind", "scenario", "held_out").agg(pl.len(), *compared)
    scams = by_scenario.filter(is_scam).sort("held_out", "scenario")
    hard = by_scenario.filter(pl.col("scenario").is_in(HARD_NEGATIVES)).sort("scenario")
    parts = []
    for title, band in slices(test).items():
        found = (
            test.with_columns(band=band)
            .group_by("band")
            .agg(
                pl.len(),
                is_scam.sum().alias("scams"),
                (pl.col("decided") != "ALLOW").filter(is_scam).mean().alias("caught"),
                (pl.col("decided") != "ALLOW").filter(~is_scam).mean().alias("honest"),
            )
            .sort("band")
        )
        parts += [
            (title, r[0].split(": ")[-1], r[1], r[2], "no scams" if r[3] is None else percent(r[3]))
            + (percent(r[4]),)
            for r in found.iter_rows()
        ]
    missed = test.filter(is_scam & (pl.col("decided") == "ALLOW"))
    false_alarms = test.filter(~is_scam).sort("probability", descending=True)
    worst = pl.concat([missed.sort("ringgit", descending=True).head(10), false_alarms.head(10)])
    # Turned around for honest payments, so the most misleading features always come first.
    honest = (worst["kind"] != "scam").to_numpy()
    misled = np.argsort(np.where(honest, -1, 1) * model.contributions(matrix(worst)).T, axis=0).T
    mistakes = [
        (
            "Missed scam" if row["kind"] == "scam" else "Honest, stopped",
            f"`{row['scenario']}`",
            round(row["ringgit"]),
            percent(row["probability"]),
            ", ".join(f"`{NAMES[i]}`" for i in by[:3]),
        )
        for row, by in zip(worst.iter_rows(named=True), misled, strict=True)
    ]
    return "\n".join(
        [
            "# Scam model: evaluation",
            "",
            "Written by `just evaluate`. Do not edit by hand. What the model is for, and what these"
            " results mean: [model card](scam.md).",
            "",
            f"- Date and commit: {datetime.now(UTC):%Y-%m-%d}, `{commit()}`",
            f"- Model `{model_path.as_posix()}`, SHA-256 `{model.sha256[:12]}`,"
            f" trained on {'this data set' if same_data else 'ANOTHER DATA SET'}."
            f" Settings: {', '.join(f'{k} {v}' for k, v in settings.items())}",
            f"- Test period: {len(test):,} transfers, {scam.sum():,} of them scams"
            f" ({scam.mean():.2%}), {test['held_out'].sum():,} of those from held-out types."
            " Payments that move stolen money on are left out, because finding them is the mule"
            " task.",
            "- Simulated data only. This does not show how the model would do at a real bank.",
            "",
            "## Compared with the rules",
            "",
            f"PR-AUC is the area under the precision-recall curve. Its range is a 95% bootstrap"
            f" interval over {RESAMPLES} draws of customers. The other columns are for the"
            f" {BUDGET:.1%} of transfers with the highest score.",
            *table(
                ["", "PR-AUC", "95% range", "Scams found", "Known types", "Held-out types"]
                + ["Scam money", "False alarms per scam"],
                strength,
            ),
            "![Precision and recall of the model and the rules](scam-precision-recall.png)",
            "",
            "Graph features arrive in Phase 5, so there is no result without them yet.",
            "",
            "## Decisions at the thresholds in use",
            "",
            f"Policy version {POLICY_VERSION} warns from a probability of"
            f" {LIVE.model.warn_from:.1%} and holds from {LIVE.model.hold_from:.1%}. The rules warn"
            f" from {policy.POLICY.warn_from} points and hold from {policy.POLICY.hold_from}.",
            *table(
                ["", "Transfers interrupted", "Held", "Scams interrupted", "Scams held"]
                + ["Scam money interrupted", "Honest payments interrupted per scam"],
                [outcome(name, column) for name, column in actions.items()],
            ),
            "Cost in ringgit, with the planning assumptions in `config/costs.toml`:",
            *table(
                ["", "Total", "Lost to scams", "Friction", "Analysts"],
                [
                    (n, *(round(float(v)) for v in (c.total, c.lost, c.friction, c.analysts)))
                    for n, c in costs
                ],
            ),
            "## Scam types",
            "",
            "Share of transfers warned or held.",
            *table(
                ["Scam", "Held out", "Transfers", *actions],
                [
                    (r[1], "yes" if r[2] else "no", r[3], *(percent(v) for v in r[4:]))
                    for r in scams.iter_rows()
                ],
            ),
            "## Honest cases that look like scams",
            "",
            "Share of transfers warned or held. Lower is better.",
            *table(
                ["Case", "Transfers", *actions],
                [(r[1], r[3], *(percent(v) for v in r[4:])) for r in hard.iter_rows()],
            ),
            "## Calibration",
            "",
            "The model learns from reports, and many victims never report or report late. If"
            " it were perfectly calibrated, it would match the reports and stay below the truth.",
            *table(
                [
                    "Predicted",
                    "Transfers",
                    "Mean prediction",
                    "Reported by the end",
                    "Really scams",
                ],
                calibration,
            ),
            "![Predicted probability against what happened](scam-reliability.png)",
            "",
            "## Slices",
            "",
            "Scams and honest transfers that the model interrupts, by group. Customer groups are"
            " used for this check only and are never a feature.",
            *table(
                ["Slice", "Group", "Transfers", "Scams", "Scams interrupted"]
                + ["Honest interrupted"],
                parts,
            ),
            "## Twenty worst mistakes",
            "",
            f"The ten largest of {len(missed):,} missed scams, and the ten honest transfers with"
            " the highest probability. The last column names the features that pushed hardest in"
            " the wrong direction.",
            *table(["Mistake", "Story", "RM", "Probability", "Misled by"], mistakes),
        ]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=FOLDER)
    parser.add_argument("--model", type=Path, default=MODEL)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    warnings.filterwarnings("ignore", message="X does not have valid feature names")
    text = evaluate(args.data, args.model, args.out)
    (args.out / "scam-report.md").write_text(text, encoding="utf-8", newline="\n")
    print(f"Written to {args.out / 'scam-report.md'}")


if __name__ == "__main__":
    main()
