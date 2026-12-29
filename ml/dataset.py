"""Writes one simulated world to Parquet files.

`visible/` holds what a bank could know. `truth/` holds the answers and is for evaluation only.
"""

import argparse
import hashlib
import json
import math
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from random import Random

import polars as pl

from app.sim.attacks import HELD_OUT_PATTERNS, HELD_OUT_SCAMS, Ring, report, start_attacks
from app.sim.engine import DAY, Session
from app.sim.normal import start_normal_life
from app.sim.world import TRAIN_SHARE, World

FOLDER = Path("data/simulated")
SESSION = list(Session.__dataclass_fields__)
TIME = pl.Datetime("us", "UTC")


def build(world: World) -> dict[str, pl.DataFrame]:
    start_normal_life(world)
    rings = start_attacks(world)
    payments, truths, reports = [], [], []
    noise = world.rng("reports")
    for p in world.engine.run():
        pay, on_app = p.pay, p.pay.channel == "app"
        payments.append(
            (
                p.id,
                p.at,
                pay.sender.id,
                pay.receiver.id,
                pay.amount_minor,
                pay.sender.currency,
                pay.channel,
                p.balance_before,
                p.device if on_app else None,
                # The bank only sees a session when the customer uses the app.
                *(getattr(pay.session, name) if on_app else None for name in SESSION),
            )
        )
        truths.append((p.id, pay.truth.kind, pay.truth.scenario, pay.truth.episode))
        if found := report(noise, p.id, p.at, pay):
            reports.append((p.id, pay.receiver.id, found.reported_at))

    mule_since = mules(rings)
    # Sorted by number, so the order of creation gives nothing away.
    accounts = sorted(world.accounts, key=lambda a: a.id)
    tables = {
        "visible/payments": frame(
            payments,
            ["payment_id", "at", "sender", "receiver", "amount_minor", "currency", "channel"]
            + ["sender_balance_minor", "device", *SESSION],
        ),
        "visible/accounts": frame(
            [(a.id, a.bank, a.currency, a.kind, a.opened_at) for a in accounts],
            ["account", "bank", "currency", "kind", "opened_at"],
        ),
        "visible/reports": frame(
            [(payment, at) for payment, _, at in reports], ["payment_id", "reported_at"]
        ),
        "visible/confirmed_mules": frame(
            confirm(world.rng("investigations"), reports, mule_since), ["account", "confirmed_at"]
        ),
        "truth/payments": frame(truths, ["payment_id", "kind", "scenario", "episode"]),
        "truth/mules": frame(
            sorted((account, ring.pattern, ring.id, ring.start) for account, ring in mule_since),
            ["account", "pattern", "ring", "since"],
        ),
        # For fairness checks only. Never a feature.
        "truth/customer_groups": frame(
            [(a.id, a.group) for a in accounts if a.kind == "person"], ["account", "group"]
        ),
    }
    return {
        name: table.with_columns(
            pl.from_epoch(column, "s").cast(TIME)
            for column in ("at", "opened_at", "reported_at", "confirmed_at", "since")
            if column in table.columns
        )
        for name, table in tables.items()
    }


def frame(rows: list[tuple], columns: list[str]) -> pl.DataFrame:
    return pl.DataFrame(rows, schema=columns, orient="row", infer_schema_length=None)


def mules(rings: list[Ring]) -> list[tuple[str, Ring]]:
    return [(member.id, ring) for ring in rings for member in ring.members]


def confirm(
    rng: Random, reports: list[tuple[int, str, int]], mule_since: list[tuple[str, Ring]]
) -> list[tuple[str, int]]:
    """The bank looks into the receiver of each report. It misses mules and wrongs honest people."""
    guilty = {account for account, _ in mule_since}
    confirmed: dict[str, int] = {}
    for _, receiver, reported_at in sorted(reports, key=lambda r: r[2]):
        if rng.random() < (0.55 if receiver in guilty else 0.04):
            done = reported_at + int(rng.lognormvariate(math.log(6), 0.7) * DAY)
            confirmed[receiver] = min(done, confirmed.get(receiver, done))
    return sorted(confirmed.items())


def splits(world: World) -> dict[str, int]:
    train_end = world.start + round(world.days * TRAIN_SHARE) * DAY
    return {
        "start": world.start,
        "train_end": train_end,
        "validation_end": world.test_start,
        "end": world.end,
    }


def digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def commit() -> str:
    """The commit that produced a result, marked when there were changes on top of it."""
    git = ["git", "describe", "--always", "--dirty", "--abbrev=7", "--exclude=*"]
    return subprocess.run(git, capture_output=True, text=True, check=True).stdout.strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--people", type=int, default=8_000)
    parser.add_argument("--days", type=int, default=180)
    parser.add_argument("--out", type=Path, default=FOLDER)
    args = parser.parse_args()
    if args.people < 200 or args.days < 30:
        parser.error("needs at least 200 people and 30 days")

    world = World(args.seed, args.people, args.days)
    tables = build(world)
    files = {}
    for name, table in tables.items():
        path = args.out / f"{name}.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        table.write_parquet(path)
        files[name] = {"rows": table.height, "sha256": digest(path)}
        print(f"{name}: {table.height:,} rows")
    manifest = {
        "seed": args.seed,
        "people": args.people,
        "days": args.days,
        "commit": commit(),
        "polars": pl.__version__,
        "python": sys.version.split()[0],
        "split": {k: datetime.fromtimestamp(v, UTC).isoformat() for k, v in splits(world).items()},
        "held_out": {"scams": HELD_OUT_SCAMS, "mule_patterns": HELD_OUT_PATTERNS},
        "files": files,
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Written to {args.out}")


if __name__ == "__main__":
    main()
