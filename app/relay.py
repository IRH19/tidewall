"""Outbox relay: publishes committed decisions to Redpanda, at least once.

Two payments that commit at the same moment can be published in either order.
"""

import json
import logging
import time

import psycopg
from confluent_kafka import KafkaException, Producer
from opentelemetry.trace import SpanKind
from psycopg.rows import dict_row

from app import kafka, telemetry
from app.models import PAYMENTS_SCORED

log = logging.getLogger("app.relay")
POLL_SECONDS = 0.2


def make_producer() -> Producer:
    # Messages give up before flush does, so a failed batch never lingers in the producer.
    return Producer(kafka.config(**{"enable.idempotence": True, "message.timeout.ms": 8000}))


def publish_batch(conn: psycopg.Connection, producer: Producer) -> int:
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            """
            SELECT id, event_id, topic, key, payload, traceparent FROM outbox
            WHERE published_at IS NULL ORDER BY id LIMIT 100 FOR UPDATE
            """
        ).fetchall()
        if not rows:
            return 0
        errors = []
        for row in rows:
            with telemetry.tracer.start_as_current_span(
                f"publish {row['topic']}",
                context=telemetry.context_from(row["traceparent"]),
                kind=SpanKind.PRODUCER,
            ):
                producer.produce(
                    row["topic"],
                    key=row["key"],
                    value=json.dumps(row["payload"]),
                    headers={"traceparent": telemetry.current_traceparent() or ""},
                    on_delivery=lambda error, _: errors.append(error) if error else None,
                )
        if producer.flush(10) or errors:
            raise KafkaException(errors[0] if errors else "delivery timed out")
        cur.execute(
            "UPDATE outbox SET published_at = now() WHERE id = ANY(%s)", ([r["id"] for r in rows],)
        )
        return len(rows)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    telemetry.setup()
    kafka.exit_on_stop()
    kafka.ensure_topic(PAYMENTS_SCORED)
    producer = make_producer()
    with psycopg.connect(autocommit=True) as conn:
        while True:
            try:
                if not publish_batch(conn, producer):
                    time.sleep(POLL_SECONDS)
            except KafkaException:
                log.warning("Redpanda did not accept the batch, will retry")
                time.sleep(1)
            kafka.beat()


if __name__ == "__main__":
    main()
