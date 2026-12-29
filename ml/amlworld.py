"""Downloads IBM AMLworld HI-Small with your own Kaggle sign-in, then checks labels and splits.

The data is published under CDLA-Sharing-1.0 and stays on this computer. See docs/data/amlworld.md.
"""

import argparse
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from ml.dataset import commit, digest

FOLDER = Path("data/amlworld")
FILE = "HI-Small_Trans.csv"
SIZE = 475_664_283  # bytes of version 8, as listed by Kaggle on 2026-12-29
DATASET = "ealtman2019/ibm-transactions-for-anti-money-laundering-aml/8"
KAGGLE = ["uv", "tool", "run", "--from", "kaggle==2.2.6", "kaggle"]
HEADER = (
    "Timestamp,From Bank,Account,To Bank,Account,Amount Received,Receiving Currency,"
    "Amount Paid,Payment Currency,Payment Format,Is Laundering"
)
# The file has two columns named Account, so the columns get names of our own.
COLUMNS = ["at", "from_bank", "from_account", "to_bank", "to_account", "received"]
COLUMNS += ["received_currency", "paid", "paid_currency", "payment_format", "laundering"]
REPORT = Path("docs/data/amlworld-report.md")
# A last day with less than this share of a usual day's rows is left over from the generator.
TAIL_SHARE = 0.01


def download() -> Path:
    path = FOLDER / FILE
    if not path.exists():
        FOLDER.mkdir(parents=True, exist_ok=True)
        command = [*KAGGLE, "datasets", "download", DATASET, "--file", FILE, "--path", str(FOLDER)]
        if subprocess.run([*command, "--unzip"]).returncode or not path.exists():
            sys.exit("Kaggle did not deliver the file. Sign in first: docs/data/amlworld.md")
    if path.stat().st_size != SIZE:
        sys.exit(f"{path} is not the expected version: delete it and run this again")
    return path


def read(path: Path) -> pl.DataFrame:
    """When each transaction happened and whether it is laundering, in time order."""
    with path.open(encoding="utf-8") as file:
        if file.readline().strip() != HEADER:
            raise ValueError(f"{path} does not have the expected columns")
    return (
        pl.scan_csv(path, has_header=False, skip_rows=1, new_columns=COLUMNS)
        .select(
            pl.col("at").str.to_datetime("%Y/%m/%d %H:%M"),
            pl.col("laundering").cast(pl.Int64),
        )
        .sort("at")
        .collect()
    )


def per_day(rows: pl.DataFrame) -> pl.DataFrame:
    return (
        rows.group_by(day=pl.col("at").dt.date())
        .agg(rows=pl.len(), laundering=pl.col("laundering").sum())
        .sort("day")
        .with_columns(share=pl.col("laundering") / pl.col("rows"))
    )


def without_tail(rows: pl.DataFrame) -> pl.DataFrame:
    days = per_day(rows)
    full = days.filter(pl.col("rows") >= TAIL_SHARE * days["rows"].median())
    return rows.filter(pl.col("at").dt.date() <= full["day"].max())


def split(rows: pl.DataFrame) -> pl.DataFrame:
    """The paper's 60/20/20 split by time. Rows of the same minute stay together."""
    cuts = [rows["at"][int(rows.height * share)] for share in (0.6, 0.8)]
    part = pl.when(pl.col("at") < cuts[0]).then(pl.lit("train"))
    part = part.when(pl.col("at") < cuts[1]).then(pl.lit("validation")).otherwise(pl.lit("test"))
    return (
        rows.group_by(part=part, maintain_order=True)
        .agg(
            first=pl.col("at").min(),
            last=pl.col("at").max(),
            rows=pl.len(),
            laundering=pl.col("laundering").sum(),
        )
        .with_columns(share=pl.col("laundering") / pl.col("rows"))
    )


def table(rows: pl.DataFrame) -> list[str]:
    lines = [f"| {' | '.join(rows.columns)} |", "|" + "---|" * rows.width]
    for row in rows.iter_rows(named=True):
        cells = [
            f"{v:.3%}" if k == "share" else f"{v:,}" if isinstance(v, int) else f"{v}"
            for k, v in row.items()
        ]
        lines.append(f"| {' | '.join(cells)} |")
    return lines


def describe(path: Path) -> str:
    rows = read(path)
    trimmed = without_tail(rows)
    laundering = rows["laundering"].sum()
    tail = rows.height - trimmed.height
    tail_laundering = laundering - trimmed["laundering"].sum()
    return "\n".join(
        [
            "# AMLworld HI-Small: label balance and splits",
            "",
            "Written by `just amlworld`. Do not edit by hand.",
            "",
            f"- Date and commit: {datetime.now(UTC):%Y-%m-%d}, `{commit()}`",
            f"- File: `{path.name}`, SHA-256 `{digest(path)}`",
            f"- Rows: {rows.height:,}. Laundering: {laundering:,} ({laundering / rows.height:.3%})",
            f"- Rows in the tail, left out of the headline split: {tail:,}."
            f" Laundering among them: {tail_laundering:,} ({tail_laundering / max(tail, 1):.1%})",
            "",
            "## Label balance per day",
            "",
            *table(per_day(rows)),
            "",
            "## Headline split: 60/20/20 by time, without the tail",
            "",
            *table(split(trimmed)),
            "",
            "## Split of the paper: 60/20/20 by time, with the tail",
            "",
            *table(split(rows)),
            "",
        ]
    )


def main() -> None:
    argparse.ArgumentParser(description=__doc__).parse_args()
    text = describe(download())
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(text, encoding="utf-8", newline="\n")
    print(f"{text}\nWritten to {REPORT}")


if __name__ == "__main__":
    main()
