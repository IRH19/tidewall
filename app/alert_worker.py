"""Opens an alert for every payment that was not simply allowed."""

import logging

import psycopg
from confluent_kafka import Consumer, KafkaException, Message
from opentelemetry.trace import SpanKind

from app import kafka, telemetry
from app.models import PAYMENTS_SCORED, Action, PaymentScored

log = logging.getLogger("app.alert_worker")
# Any fixed number works, as long as only this worker uses it.
ALERT_ORDER_LOCK = 4_201


def open_alert(conn: psycopg.Connection, event: PaymentScored) -> bool:
    """Returns False for a repeated event."""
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
    return bool(opened)


def handle(conn: psycopg.Connection, message: Message) -> None:
    headers = dict(message.headers() or [])
    traceparent = headers.get("traceparent", b"").decode()
    with telemetry.tracer.start_as_current_span(
        f"process {message.topic()}",
        context=telemetry.context_from(traceparent),
        kind=SpanKind.CONSUMER,
    ):
        # shortcut: an unreadable event stops the worker, until Phase 3 adds a dead letter topic.
        event = PaymentScored.model_validate_json(message.value())
        if event.action != Action.ALLOW:
            open_alert(conn, event)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    telemetry.setup()
    kafka.exit_on_stop()
    kafka.ensure_topic(PAYMENTS_SCORED)
    consumer = Consumer(
        kafka.config(
            **{
                "group.id": "alerts",
                "enable.auto.commit": False,
                "auto.offset.reset": "earliest",
                # How long a killed worker blocks its replacement. The default is 45 seconds.
                "session.timeout.ms": 10_000,
            }
        )
    )
    consumer.subscribe([PAYMENTS_SCORED])
    try:
        with psycopg.connect(autocommit=True) as conn:
            while True:
                kafka.beat()
                message = consumer.poll(1)
                if message is None:
                    continue
                if message.error():
                    if message.error().fatal():
                        raise KafkaException(message.error())
                    log.warning("consumer: %s", message.error())
                    continue
                handle(conn, message)
                # Only after the database commit, so a crash repeats the event instead of losing it.
                consumer.commit(message, asynchronous=False)
    finally:
        consumer.close()


if __name__ == "__main__":
    main()
