import json

import psycopg
import pytest
from confluent_kafka import Consumer, KafkaException, Producer

from app import alert_worker, kafka, relay
from app.models import PAYMENTS_SCORED

DECISION = "11111111-1111-4111-8111-111111111111"
EVENT = "22222222-2222-4222-8222-222222222222"
TRACE = "0af7651916cd43dd8448eb211c80319c"


def record(db, action="HOLD"):
    db.execute(
        "INSERT INTO decisions VALUES (%s, 'c', 'k', '', '', '1111', '', '2222', 1, 'MYR', '{}',"
        " 'r', 100, %s, '{}')",
        (DECISION, action),
    )
    event = {"version": 1, "event_id": EVENT, "decision_id": DECISION, "action": action}
    db.execute(
        "INSERT INTO outbox (event_id, topic, key, payload, traceparent) VALUES (%s,%s,'k',%s,%s)",
        (EVENT, PAYMENTS_SCORED, json.dumps(event), f"00-{TRACE}-b7ad6b7169203331-01"),
    )


@pytest.fixture
def conn(db):
    with psycopg.connect(autocommit=True) as service:
        yield service


def test_a_repeated_event_opens_one_alert(db, conn, redpanda):
    kafka.ensure_topic(PAYMENTS_SCORED)
    kafka.ensure_topic(PAYMENTS_SCORED)  # already there is fine
    record(db)
    producer = relay.make_producer()
    assert relay.publish_batch(conn, producer) == 1
    assert relay.publish_batch(conn, producer) == 0
    # The relay died after publishing and before saving that it did.
    db.execute("UPDATE outbox SET published_at = NULL")
    assert relay.publish_batch(conn, producer) == 1

    consumer = Consumer(kafka.config(**{"group.id": "test", "auto.offset.reset": "earliest"}))
    consumer.subscribe([PAYMENTS_SCORED])
    messages = [m for _ in range(40) if (m := consumer.poll(0.5)) and not m.error()][:2]
    consumer.close()
    assert len(messages) == 2
    assert TRACE in dict(messages[0].headers())["traceparent"].decode()

    for message in messages:
        alert_worker.handle(conn, message)
    assert db.execute("SELECT id::text, decision_id::text FROM alerts").fetchall() == [
        (EVENT, DECISION)
    ]


def test_events_wait_while_redpanda_is_down(db, conn):
    record(db)
    unreachable = Producer({"bootstrap.servers": "127.0.0.1:1", "message.timeout.ms": 500})
    with pytest.raises(KafkaException):
        relay.publish_batch(conn, unreachable)
    assert db.execute("SELECT published_at FROM outbox").fetchall() == [(None,)]


def test_allowed_payments_open_no_alert(db, conn):
    class Allowed:
        def headers(self):
            return None

        def topic(self):
            return PAYMENTS_SCORED

        def value(self):
            return json.dumps({"event_id": EVENT, "decision_id": DECISION, "action": "ALLOW"})

    record(db, "ALLOW")
    alert_worker.handle(conn, Allowed())
    assert db.execute("SELECT count(*) FROM alerts").fetchone() == (0,)
