"""Opens an alert for every payment that was not simply allowed."""

import logging

import psycopg

from app import consumer, kafka, telemetry
from app.models import PAYMENTS_SCORED, Action, PaymentScored

# Any fixed number works, as long as only this worker uses it.
ALERT_ORDER_LOCK = 4_201


def open_alert(conn: psycopg.Connection, event: PaymentScored) -> None:
    """A repeated event changes nothing."""
    if event.action == Action.ALLOW:
        return
    with conn.transaction():
        # One writer at a time, so sequence numbers become visible in order and no stream skips one.
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (ALERT_ORDER_LOCK,))
        opened = conn.execute(
            "INSERT INTO alerts (id, decision_id, traceparent) VALUES (%s, %s, %s)"
            " ON CONFLICT DO NOTHING",
            (event.event_id, event.decision_id, telemetry.current_traceparent()),
        ).rowcount
        if opened:
            conn.execute("NOTIFY alerts")


class Database:
    """One connection, opened again after it was lost."""

    def __init__(self) -> None:
        self.conn: psycopg.Connection | None = None

    def connect(self) -> None:
        if self.conn:
            self.conn.close()
        self.conn = psycopg.connect(autocommit=True)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    telemetry.setup()
    kafka.exit_on_stop()
    kafka.ensure_topic(PAYMENTS_SCORED)
    kafka.ensure_topic(consumer.DEAD)
    database = Database()
    consumer.run("alerts", lambda event: open_alert(database.conn, event), database.connect)


if __name__ == "__main__":
    main()
