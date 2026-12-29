"""The shared features, computed offline by playing past transfers in time order."""

from collections import defaultdict
from collections.abc import Iterable, Iterator

import polars as pl

from app import features
from app.features import HISTORY_LIMIT, SESSION_FEATURES, Entry, History, Payment
from app.history import Transfer, entries

MILLISECONDS = pl.Datetime("ms", "UTC")


class Past:
    """What Valkey holds live, kept in memory."""

    def __init__(self) -> None:
        self.histories: dict[str, list[Entry]] = defaultdict(list)
        self.first_paid: dict[tuple[str, str], int] = {}

    def before(self, payment: Payment) -> History:
        first = self.first_paid.get((payment.sender, payment.receiver))
        return History(self.histories[payment.sender], self.histories[payment.receiver], first)

    def add(self, transfer: Transfer) -> None:
        sides = zip((transfer.sender, transfer.receiver), entries(transfer), strict=True)
        for account, entry in sides:
            history = self.histories[account]
            history.append(entry)
            if len(history) > 1 and history[-2] > entry:
                history.sort()
            if len(history) > 5 * HISTORY_LIMIT:
                del history[: -2 * HISTORY_LIMIT]
        self.first_paid.setdefault((transfer.sender, transfer.receiver), transfer.at)


def play(payments: Iterable[tuple[str, Payment]]) -> Iterator[dict]:
    """Features of each payment, given in time order with an ID."""
    past = Past()
    for payment_id, p in payments:
        yield features.compute(p, past.before(p))
        past.add(Transfer(payment_id, p.at, p.sender, p.receiver, p.amount_minor))


def app_transfers(tables: dict[str, pl.DataFrame]) -> pl.DataFrame:
    """The transfers that the scoring API sees: those that customers send from the app."""
    opened = tables["visible/accounts"].select("account", "opened_at")
    return (
        tables["visible/payments"]
        .filter(pl.col("channel") == "app")
        .join(opened, left_on="sender", right_on="account", how="left")
        .join(opened, left_on="receiver", right_on="account", how="left", suffix="_receiver")
        .sort("payment_id")
    )


def offline(transfers: pl.DataFrame) -> pl.DataFrame:
    """One row of features per transfer, in the same order."""
    times = transfers.with_columns(
        pl.col("at", "opened_at", "opened_at_receiver").cast(MILLISECONDS).cast(pl.Int64)
    )
    payments = (
        (
            str(row["payment_id"]),
            Payment(
                at=row["at"],
                sender=row["sender"],
                receiver=row["receiver"],
                amount_minor=row["amount_minor"],
                currency=row["currency"],
                sender_balance_minor=row["sender_balance_minor"],
                sender_opened_at=row["opened_at"],
                receiver_opened_at=row["opened_at_receiver"],
                session={name: row[name] for name in SESSION_FEATURES},
            ),
        )
        for row in times.iter_rows(named=True)
    )
    return pl.DataFrame(list(play(payments)), schema=list(features.NAMES), infer_schema_length=None)
