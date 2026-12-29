"""Checks the simulated data set and writes docs/data/simulator-report.md with its charts."""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import matplotlib
import numpy as np
import polars as pl
from sklearn.metrics import average_precision_score

from app.sim.attacks import HELD_OUT_SCAMS
from app.sim.normal import HARD_NEGATIVES
from ml import checks, policy
from ml.dataset import FOLDER, commit

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402  the backend is chosen first

OUT = Path("docs/data")
BLUE, ORANGE, INK, SOFT, GRID = "#257de0", "#f47230", "#191919", "#666666", "#e4e4e4"
MAJOR = pl.col("amount_minor") / 100


def table(header: list[str], rows: list[tuple]) -> list[str]:
    """Names go left and numbers go right."""
    sides = ["---:" if show(cell)[0].isdigit() else "---" for cell in rows[0]]
    lines = [header, sides, *([str(cell) for cell in map(show, row)] for row in rows)]
    return ["", *(f"| {' | '.join(line)} |" for line in lines), ""]


def show(cell) -> str:
    if isinstance(cell, float):
        return "none" if np.isnan(cell) else f"{cell:.3f}" if cell <= 1 else f"{cell:,.0f}"
    return f"{cell:,}" if isinstance(cell, int) else str(cell)


def percent(value: float) -> str:
    return "none" if np.isnan(value) else f"{value:.1%}"


def chart(
    name: str,
    title: str,
    x_label: str,
    y_label: str,
    lines: dict,
    out: Path,
    reference: tuple | None = None,
    marker: str | None = None,
    **axis,
):
    """All lines share one scale. `reference` is a thin line for comparison."""
    figure, plot = plt.subplots(figsize=(7.2, 3.4), layout="constrained")
    for (label, (x, y)), color in zip(lines.items(), (BLUE, ORANGE), strict=False):
        plot.plot(
            x, y, color=color, linewidth=2, label=label, solid_capstyle="round", marker=marker
        )
    if reference:
        plot.plot(*reference, color=SOFT, linewidth=1, linestyle="dashed", zorder=1)
    if len(lines) > 1:
        figure.legend(frameon=False, labelcolor=INK, loc="outside upper right", ncols=2)
    plot.set_title(title, loc="left", color=INK, fontsize=11)
    plot.set_xlabel(x_label, color=SOFT)
    plot.set_ylabel(y_label, color=SOFT)
    plot.set(**axis)
    plot.set_ylim(bottom=0)
    plot.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1, decimals=0))
    plot.tick_params(which="both", colors=SOFT, length=0)
    plot.grid(axis="y", color=GRID, linewidth=1)
    plot.set_axisbelow(True)
    plot.spines[:].set_visible(False)
    out.mkdir(parents=True, exist_ok=True)
    figure.savefig(out / f"{name}.png", dpi=160, metadata={"Software": None})
    plt.close(figure)


def draw(rows: pl.DataFrame, out: Path) -> None:
    honest = rows.filter((pl.col("kind") == "normal") & pl.col("first_payment_to_payee"))
    scam = rows.filter(pl.col("kind") == "scam")
    groups = {"Honest, new payee": honest, "Scam": scam}
    edges = np.logspace(0, 5.5, 34)
    middles = np.sqrt(edges[:-1] * edges[1:])

    def share(values: pl.Series, bins) -> np.ndarray:
        return np.histogram(values.to_numpy(), bins=bins)[0] / len(values)

    chart(
        "amounts",
        "Amounts of scams and of honest payments to a new payee",
        "Amount in RM or S$ (logarithmic)",
        "Share of payments",
        {k: (middles, share(g.select(MAJOR).to_series(), edges)) for k, g in groups.items()},
        out,
        xscale="log",
        xticks=[1, 10, 100, 1_000, 10_000, 100_000],
        xticklabels=["1", "10", "100", "1,000", "10K", "100K"],
    )
    chart(
        "hours",
        "Hours of scams and of honest payments to a new payee",
        "Local hour of the day",
        "Share of payments",
        {k: (np.arange(24), share(g["hour"], np.arange(25))) for k, g in groups.items()},
        out,
        xticks=range(0, 24, 3),
    )
    delay = scam.select((pl.col("reported_at") - pl.col("at")).dt.total_days()).to_series()
    days = np.arange(0, 91)
    known = np.array([(delay <= d).sum() for d in days]) / len(delay)
    chart(
        "report-delay",
        "How many scam payments the bank knows about, by days since the payment",
        "Days since the payment",
        "Share reported",
        {"Reported": (days, known)},
        out,
        xticks=range(0, 91, 15),
        ylim=(0, 1),
    )


def describe_policy(rows: pl.DataFrame, split: dict, out: Path) -> str:
    """Writes how the thresholds were chosen, and what the policy does on payments it never saw."""
    train = rows.filter(pl.col("at") < split["train_end"])
    known = (train["reported_at"] < split["validation_end"]).fill_null(False).to_numpy()
    test = rows.filter((pl.col("at") >= split["validation_end"]) & (pl.col("kind") != "mule"))
    scam = (test["kind"] == "scam").to_numpy()
    live = policy.POLICY
    best = policy.cheapest(train, known)
    options = [
        ("No interruptions", 101, 101),
        ("In use", live.warn_from, live.hold_from),
        ("20 points stricter", live.warn_from - 20, live.hold_from - 20),
        ("20 points looser", live.warn_from + 20, live.hold_from + 20),
    ]
    held_out = test["scenario"].is_in(HELD_OUT_SCAMS).to_numpy()
    scores = test["score"].to_numpy()
    steps = range(100, 0, -policy.STEP)
    stopped = [100 * (scores >= step).mean() for step in steps]
    chart(
        "policy-trade-off",
        "Scams interrupted, by how many payments are interrupted",
        "Payments warned or held (%)",
        "Share of scams",
        {
            name: (stopped, [(scores[group] >= step).mean() for step in steps])
            for name, group in (("Known scams", scam & ~held_out), ("Held-out scams", held_out))
        },
        out,
        xlim=(0, 15),
        ylim=(0, 1),
    )

    def costs(rows: pl.DataFrame, scam: np.ndarray) -> list[str]:
        measured = [(name, policy.cost(rows, scam, w, h)) for name, w, h in options]
        return table(
            ["Thresholds", "Warn, hold from", "Total cost, RM", "Lost to scams", "Friction"]
            + ["Analysts", "Payments warned", "Held", "Scams warned or held", "Scams held"],
            [
                (name, "none" if c.warn_from > 100 else f"{c.warn_from}, {c.hold_from}")
                + tuple(round(float(v)) for v in (c.total, c.lost, c.friction, c.analysts))
                + tuple(percent(v) for v in (c.warned, c.held, c.scams_stopped, c.scams_held))
                for name, c in measured
            ],
        )

    return "\n".join(
        [
            "# Decision policy: report",
            "",
            "Written by `just data`. Do not edit by hand. The policy is"
            f" `migrations/policies/{policy.POLICY_VERSION}.json`, and the costs are planning"
            " assumptions in `config/costs.toml`, not measurements.",
            "",
            f"- Date and commit: {datetime.now(UTC):%Y-%m-%d}, `{commit()}`",
            f"- Cheapest thresholds on the training period: warn from {best.warn_from}, hold from"
            f" {best.hold_from}. In use: {live.warn_from} and {live.hold_from}",
            "",
            "## Rules",
            "",
            f"On {len(train):,} transfers of the training period. A scam here is one that a"
            f" customer had reported by the end of the validation period: {known.sum():,}. The"
            " fitted weight is a logistic regression coefficient times 20. The points in use are"
            " rounded by hand from an earlier fit.",
            *table(
                ["Reason", "Conditions", "Points", "Applies to", "Of those, scams", "Fitted"],
                [
                    (
                        rule.reason.value,
                        " and ".join(f"`{c.feature}` {c.op} {c.value}" for c in rule.when),
                        str(rule.points) if rule.points else f"at least {rule.at_least}",
                        hits,
                        percent(rate),
                        f"{weight:.0f}" if rule.points else "hard rule",
                    )
                    for rule, hits, rate, weight in policy.rule_strength(train, known)
                ],
            ),
            "## Costs on the training period",
            "",
            "This is what the thresholds were chosen on. The two shifted rows show the trade-off.",
            *costs(train, known),
            "## Costs on the test period",
            "",
            f"{len(test):,} transfers that nothing was chosen on, with the true answers:"
            f" {scam.sum():,} scams. More scams are visible here than a bank would know about.",
            *costs(test, scam),
            "![Scams interrupted, by how many payments are interrupted](policy-trade-off.png)",
            "",
        ]
    )


def describe(folder: Path, out: Path) -> tuple[dict[str, str], list[str]]:
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    tables = checks.load(folder)
    split = {k: datetime.fromisoformat(v) for k, v in manifest["split"].items()}
    problems = checks.broken_rules(tables, manifest, split)
    rows = checks.app_payments(tables)
    draw(rows, out)

    held_out = manifest["held_out"]["scams"] + manifest["held_out"]["mule_patterns"]
    part = pl.when(pl.col("at") < split["train_end"]).then(pl.lit("train"))
    part = part.when(pl.col("at") < split["validation_end"]).then(pl.lit("validation"))
    everything = (
        tables["visible/payments"]
        .join(tables["truth/payments"], on="payment_id")
        .with_columns(part=part.otherwise(pl.lit("test")))
    )
    rows = policy.with_decisions(rows)
    is_scam = pl.col("kind") == "scam"

    parts = everything.group_by("part", maintain_order=True).agg(
        pl.len(),
        (pl.col("channel") == "app").sum().alias("app"),
        is_scam.sum().alias("scam"),
        (pl.col("kind") == "mule").sum().alias("mule"),
    )
    held_table = (
        everything.filter(pl.col("kind") != "normal")
        .group_by("kind", "scenario")
        .agg(
            *((pl.col("part") == p).sum().alias(p) for p in ("train", "validation", "test")),
            stories=pl.col("episode").n_unique(),
        )
        .sort("kind", "scenario", descending=[True, False])
        .with_columns(
            held=pl.col("scenario").is_in(held_out).replace_strict({True: "yes", False: "no"})
        )
    )
    shapes = (
        rows.filter(pl.col("kind") != "mule")
        .group_by("kind", "scenario")
        .agg(
            pl.len(),
            MAJOR.quantile(0.05).alias("low"),
            MAJOR.median().alias("middle"),
            MAJOR.quantile(0.95).alias("high"),
            pl.col("share_of_balance").median(),
            pl.col("active_call").mean(),
            pl.col("first_payment_to_payee").mean(),
        )
        .sort("kind", "scenario")
    )
    hard = (
        everything.filter(pl.col("scenario").is_in(HARD_NEGATIVES))
        .group_by("scenario")
        .agg(pl.len(), (pl.col("channel") == "app").sum().alias("app"))
        .join(
            rows.group_by("scenario").agg(
                (pl.col("action") != "ALLOW").mean().alias("stopped"),
                (pl.col("action") == "HOLD").mean().alias("held"),
            ),
            on="scenario",
            how="left",
        )
        .sort("scenario")
    )
    absent = sorted(set(HARD_NEGATIVES) - set(hard["scenario"])) + sorted(
        set(held_out) - set(held_table["scenario"])
    )
    problems += [f"{name} never happens" for name in absent]

    scams = rows.filter(is_scam)
    in_train = scams.filter(pl.col("at") < split["train_end"])
    known = in_train.filter(pl.col("reported_at") < split["train_end"]).height
    ever = 1 - scams["reported_at"].null_count() / scams.height
    delay = scams.select((pl.col("reported_at") - pl.col("at")).dt.total_seconds() / 86_400)
    wrong = rows.filter((pl.col("kind") == "normal") & pl.col("reported_at").is_not_null()).height
    guilty = set(tables["truth/mules"]["account"])
    confirmed = tables["visible/confirmed_mules"]["account"].to_list()
    found = len(guilty.intersection(confirmed))

    strength, luck = checks.column_strength(rows), checks.luck_limit(rows)
    problems += [
        f"{name} alone separates scams with AUC {auc:.2f}"
        for name, auc in strength.items()
        if auc > (luck if name in checks.MEANINGLESS else checks.MAX_COLUMN_AUC)
    ]
    test, scores = checks.baselines(rows, split)
    truth = (test["kind"] == "scam").to_numpy()
    unseen = test["scenario"].is_in(manifest["held_out"]["scams"]).to_numpy()
    results = []
    for name, values in scores.items():
        precision = float(average_precision_score(truth, values))
        if precision > checks.MAX_AVERAGE_PRECISION:
            problems.append(f"{name} is too good to be true: {precision:.2f}")
        seen_recall = checks.recall_at_budget(test, values, truth & ~unseen)
        unseen_recall = checks.recall_at_budget(test, values, unseen)
        results.append((name, precision, percent(seen_recall), percent(unseen_recall)))
    mule = checks.mule_baseline(tables, split)
    if mule["average_precision"] > checks.MAX_AVERAGE_PRECISION:
        problems.append(f"mules are too easy to find: {mule['average_precision']:.2f}")

    text = [
        "# Simulated data: report",
        "",
        "Written by `just data`. Do not edit by hand. What the data is for and how it is made:"
        " [data sheet](simulator.md).",
        "",
        f"- Date and commit: {datetime.now(UTC):%Y-%m-%d}, `{commit()}`",
        f"- Seed {manifest['seed']}, {manifest['people']:,} people, {manifest['days']} days,"
        f" Python {manifest['python']}, Polars {manifest['polars']}",
        f"- Checks: {'all passed' if not problems else 'FAILED: ' + '; '.join(problems)}",
        "",
        "## Size and split",
        "",
        "The split follows time. App transfers are the payments that get a risk score.",
        *table(
            ["Period", "Payments", "App transfers", "Scam", "Mule", "Scams per 1,000 transfers"],
            [(*r[:5], f"{r[3] / r[2] * 1_000:.1f}") for r in parts.iter_rows()],
        ),
        "## Attacks, and which are held out",
        "",
        "Held-out attacks happen only in the test period, so no model can learn them.",
        *table(
            ["Kind", "Attack", "Train", "Validation", "Test", "Stories", "Held out"],
            list(held_table.iter_rows()),
        ),
        "## Honest cases that look like attacks",
        "",
        "The last two columns show how often the live policy would warn about or hold"
        " these payments, or only hold them. Payments that do not start in the app get no"
        " score.",
        *table(
            ["Case", "Payments", "In the app", "Warned or held", "Held"],
            [
                (*r[:3], *("not scored" if v is None else percent(v) for v in r[3:]))
                for r in hard.iter_rows()
            ],
        ),
        "## Distributions",
        "",
        "![Amounts of scams and of honest payments to a new payee](amounts.png)",
        "",
        "![Hours of scams and of honest payments to a new payee](hours.png)",
        "",
        "App transfers by story. Amounts are in ringgit or Singapore dollars.",
        *table(
            ["Kind", "Story", "Transfers", "Amount, 5%", "Median", "95%"]
            + ["Median share of balance", "On a call", "First payment to payee"],
            list(shapes.iter_rows()),
        ),
        "## Late and imperfect labels",
        "",
        "![Share of scam payments reported by days since the payment](report-delay.png)",
        "",
        f"- Scam payments that are ever reported: {percent(ever)}",
        f"- Median delay of those reports: {delay.to_series().median():.1f} days",
        f"- Scam payments of the training period that the bank knows about when it ends:"
        f" {known:,} of {in_train.height:,} ({percent(known / in_train.height)})",
        f"- Honest payments reported by mistake: {wrong:,}",
        f"- Mule accounts the bank ever confirms: {found:,} of {len(guilty):,}."
        f" Honest accounts confirmed by mistake: {len(confirmed) - found:,}",
        "",
        "## Leakage checks",
        "",
        "How well one column alone separates scams from honest transfers, as ROC AUC. 0.5 is a coin"
        f" toss. The check fails above {checks.MAX_COLUMN_AUC}, or above"
        f" {luck:.3f}, which luck can reach, for the columns that carry no meaning.",
        *table(
            ["Column", "AUC", "Should mean something"],
            [
                (f"`{name}`", auc, "no" if name in checks.MEANINGLESS else "yes")
                for name, auc in sorted(strength.items(), key=lambda item: -item[1])
            ],
        ),
        "## Simple baselines",
        "",
        f"Trained on the training period and scored on {len(test):,} transfers of the test period,"
        f" {int(truth.sum()):,} of them scams and {int(unseen.sum()):,} of those from held-out"
        " types. Payments that move stolen money on are left out here, because finding them is the"
        f" mule task. Recall is the share of scams found when only {checks.ALERT_BUDGET:.1%} of"
        " transfers may raise an alert. The check fails when average precision is above"
        f" {checks.MAX_AVERAGE_PRECISION}.",
        *table(
            ["Baseline", "Average precision", "Recall, known scams", "Recall, held-out scams"],
            results,
        ),
        "These exist to test the data. The product's model has its own"
        " [report](../models/scam-report.md).",
        "",
        f"Mule accounts: boosted trees on seven simple totals per account reach an average"
        f" precision of {mule['average_precision']:.3f} over {mule['accounts']:,} accounts of the"
        f" test period, {mule['mules']:,} of them active mules. This one trains on perfect labels.",
        "",
    ]
    reports = {
        "simulator-report.md": "\n".join(text),
        "policy-report.md": describe_policy(rows, split, out),
    }
    return reports, problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=FOLDER)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    reports, problems = describe(args.data, args.out)
    for name, text in reports.items():
        (args.out / name).write_text(text, encoding="utf-8", newline="\n")
        print(f"Written to {args.out / name}")
    if problems:
        sys.exit("Data checks failed: " + "; ".join(problems))
    print("All data checks passed")


if __name__ == "__main__":
    main()
