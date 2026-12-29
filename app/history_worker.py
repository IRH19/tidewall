"""Keeps the live history in Valkey up to date with the decisions in PostgreSQL.

shortcut: held and blocked payments count as sent, until Phase 7 records how each one ended.
"""

import logging
from collections.abc import Iterator
from itertools import batched

import psycopg

from app import consumer, history, kafka, telemetry
from app.history import Transfer, short
from app.models import PAYMENTS_SCORED, PaymentScored

log = logging.getLogger("app.history_worker")
# What Valkey may have lost in a crash is written again from the decisions of this last while.
CATCH_UP = "1 hour"
TRANSFERS = """
    SELECT id, floor(extract(epoch FROM initiated_at) * 1000)::bigint, sender_token, receiver_token,
           amount_minor
    FROM decisions
"""
RECENT = TRANSFERS + "WHERE created_at > now() - %s::interval"
ONE = TRANSFERS + "WHERE id = %s"


def transfer(row: tuple) -> Transfer:
    decision_id, at, sender, receiver, amount = row
    return Transfer(decision_id.hex[:16], at, short(sender), short(receiver), amount)


class Worker:
    def __init__(self) -> None:
        self.conn: psycopg.Connection | None = None
        self.store = history.connect(timeout=5)

    def start(self) -> None:
        """Fills an empty Valkey from every decision, and repairs a running one."""
        if self.conn:
            self.conn.close()
        self.conn = psycopg.connect(autocommit=True)
        empty = not self.store.exists(history.READY)
        age = "infinity" if empty else CATCH_UP
        count = 0
        for batch in batched(self.rows(age), 500, strict=False):
            history.write(self.store, map(transfer, batch), filling=True)
            count += len(batch)
            kafka.beat()
        self.store.set(history.READY, 1)
        log.info("history %s from %d decisions", "filled" if empty else "repaired", count)

    def rows(self, age: str) -> Iterator[tuple]:
        with self.conn.transaction(), self.conn.cursor(name="transfers") as cur:
            yield from cur.execute(RECENT, (age,))

    def handle(self, event: PaymentScored) -> None:
        row = self.conn.execute(ONE, (event.decision_id,)).fetchone()
        if not row:
            raise LookupError("no such decision")
        history.write(self.store, [transfer(row)])


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    telemetry.setup()
    kafka.exit_on_stop()
    kafka.ensure_topic(PAYMENTS_SCORED)
    kafka.ensure_topic(consumer.DEAD)
    worker = Worker()
    consumer.run("history", worker.handle, worker.start)


if __name__ == "__main__":
    main()
