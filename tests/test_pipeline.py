"""From the outbox through Redpanda to the workers, including everything that can go wrong."""

import json
import threading
from types import SimpleNamespace

import httpx
import psycopg
import pytest
from confluent_kafka import Consumer, KafkaException, Producer

from app import alert_worker, consumer, history, kafka, relay, replay, schemas
from app.consumer import DEAD
from app.features import DAY
from app.history_worker import Worker
from app.models import PAYMENTS_SCORED, PaymentScored

DECISION = "11111111-1111-4111-8111-111111111111"
EVENT = "22222222-2222-4222-8222-222222222222"
TRACE = "0af7651916cd43dd8448eb211c80319c"


def decide(db, decision=DECISION, action="HOLD", sender="s" * 64, age="0 days"):
    db.execute(
        """
        INSERT INTO decisions (id, client_id, idempotency_key, request_hash, sender_token,
            sender_last4, receiver_token, receiver_last4, amount_minor, currency, initiated_at,
            features, policy_version, score, action, reasons, created_at)
        SELECT %s, 'c', gen_random_uuid(), '', %s, '1111', repeat('r', 64), '2222', 700, 'MYR', t,
            '{}', 1, 100, %s, '{}', t FROM (SELECT now() - %s::interval AS t)
        """,
        (decision, sender, action, age),
    )


def record(db, action="HOLD"):
    decide(db, action=action)
    event = {"version": 1, "event_id": EVENT, "decision_id": DECISION, "action": action}
    db.execute(
        "INSERT INTO outbox (event_id, topic, key, payload, traceparent) VALUES (%s,%s,'k',%s,%s)",
        (EVENT, PAYMENTS_SCORED, json.dumps(event), f"00-{TRACE}-b7ad6b7169203331-01"),
    )


@pytest.fixture
def conn(db):
    with psycopg.connect(autocommit=True) as service:
        yield service


@pytest.fixture
def topics(redpanda):
    for topic in (PAYMENTS_SCORED, DEAD, DEAD):  # already there is fine
        kafka.ensure_topic(topic)


def message(value, headers=()):
    return SimpleNamespace(
        value=lambda: value,
        headers=lambda: list(headers),
        topic=lambda: PAYMENTS_SCORED,
        key=lambda: b"k",
    )


def read(topic, count):
    """The next messages of a topic, for one shared test group."""
    settings = {"group.id": "test", "auto.offset.reset": "earliest", "enable.auto.commit": False}
    reader = Consumer(kafka.config(**settings))
    reader.subscribe([topic])
    found = []
    for _ in range(60):
        if len(found) < count and (m := reader.poll(0.5)) and not m.error():
            found.append(m)
            reader.commit(m, asynchronous=False)
        if len(found) == count:
            break
    reader.close()
    assert len(found) == count
    return found


def test_a_repeated_event_opens_one_alert(db, conn, topics):
    record(db)
    producer = consumer.make_producer()
    assert relay.publish_batch(conn, producer) == 1
    assert relay.publish_batch(conn, producer) == 0
    # The relay died after publishing and before saving that it did.
    db.execute("UPDATE outbox SET published_at = NULL")
    assert relay.publish_batch(conn, producer) == 1

    messages = read(PAYMENTS_SCORED, 2)
    assert TRACE in dict(messages[0].headers())["traceparent"].decode()
    for m in messages:
        consumer.process(m, "alerts", lambda e: alert_worker.open_alert(conn, e), producer)
    assert db.execute("SELECT id::text, decision_id::text FROM alerts").fetchall() == [
        (EVENT, DECISION)
    ]


def test_events_wait_while_redpanda_is_down(db, conn):
    record(db)
    unreachable = Producer({"bootstrap.servers": "127.0.0.1:1", "message.timeout.ms": 500})
    with pytest.raises(KafkaException):
        relay.publish_batch(conn, unreachable)
    assert db.execute("SELECT published_at FROM outbox").fetchall() == [(None,)]


def event(action="HOLD", decision=DECISION):
    return PaymentScored(event_id=EVENT, decision_id=decision, action=action)


def test_only_allowed_payments_open_no_alert(db, conn):
    decide(db)
    alert_worker.open_alert(conn, event("ALLOW"))
    assert db.execute("SELECT count(*) FROM alerts").fetchone() == (0,)
    alert_worker.open_alert(conn, event("BLOCK"))
    assert db.execute("SELECT count(*) FROM alerts").fetchone() == (1,)


def test_hopeless_events_move_aside_and_can_be_replayed(db, conn, topics):
    producer = consumer.make_producer()

    def handle(e):
        alert_worker.open_alert(conn, e)

    good = event().model_dump_json().encode()
    trace = ("traceparent", f"00-{TRACE}-b7ad6b7169203331-01".encode())
    # Unreadable, and about a decision that does not exist (yet).
    consumer.process(message(b"not json"), "alerts", handle, producer)
    consumer.process(message(good, [trace]), "alerts", handle, producer)
    dead = {m.value(): dict(m.headers()) for m in read(DEAD, 2)}
    assert dead[b"not json"]["dead-reason"] == b"ValidationError"
    assert dead[good]["dead-reason"] == b"ForeignKeyViolation"
    assert dead[good]["dead-group"] == b"alerts"
    assert TRACE in dead[good]["traceparent"].decode()

    decide(db)
    assert replay.replay() == 2
    assert replay.replay() == 0
    back = read(PAYMENTS_SCORED, 2)
    for m in back:
        consumer.process(m, "history", handle, producer)  # not meant for this worker
    assert db.execute("SELECT count(*) FROM alerts").fetchone() == (0,)
    for m in back:
        consumer.process(m, "alerts", handle, producer)
    assert db.execute("SELECT count(*) FROM alerts").fetchone() == (1,)
    # The unreadable event died once more, and did not multiply.
    assert replay.replay() == 1


def test_a_worker_recovers_from_a_lost_connection_without_losing_the_event(db, topics, monkeypatch):
    record(db)
    with psycopg.connect(autocommit=True) as service:
        relay.publish_batch(service, consumer.make_producer())
    monkeypatch.setattr(consumer, "RETRY_SECONDS", 0)
    monkeypatch.setattr(kafka, "beat", lambda: None)
    starts, seen, done = [], [], threading.Event()

    class Stopped(BaseException):
        """Ends the endless loop, as a stop signal does."""

    def handle(e):
        if str(e.decision_id) != DECISION:
            return
        seen.append(e)
        if len(seen) == 1:
            raise psycopg.OperationalError("the connection is gone")
        done.set()
        raise Stopped

    with pytest.raises(Stopped):
        consumer.run("recovery", handle, lambda: starts.append(1))
    assert done.is_set()
    assert len(starts) == 2


def history_of(store, account):
    return store.zrange(f"h:{account}", 0, -1, withscores=True)


def test_an_empty_valkey_is_filled_from_the_decisions(db, conn, store, monkeypatch):
    monkeypatch.setattr(kafka, "beat", lambda: None)
    store.flushall()
    decide(db, age="20 days")
    decide(db, EVENT, sender="t" * 64)
    worker = Worker()
    worker.start()
    assert store.exists(history.READY)
    assert len(history_of(store, "r" * 16)) == 2
    first = db.execute(
        "SELECT floor(extract(epoch FROM initiated_at) * 1000) FROM decisions WHERE id = %s",
        (DECISION,),
    ).fetchone()[0]
    assert store.zscore("p:" + "s" * 16, "r" * 16) == first

    # Valkey loses everything while the worker runs.
    store.flushall()
    with pytest.raises(history.NotReadyError):
        worker.handle(event())
    worker.start()
    before = history_of(store, "r" * 16)
    worker.handle(event())
    assert history_of(store, "r" * 16) == before


def test_a_running_valkey_is_repaired_with_recent_decisions_only(db, conn, store, monkeypatch):
    monkeypatch.setattr(kafka, "beat", lambda: None)
    decide(db, age="20 days")
    decide(db, EVENT, sender="t" * 64)
    Worker().start()
    assert len(history_of(store, "r" * 16)) == 1


def test_old_history_is_removed(store):
    now = int(history.time.time() * 1_000)
    old = history.Transfer("1", now - (history.KEEP_DAYS + 1) * DAY, "a", "b", 1)
    history.write(store, [old, history.Transfer("2", now, "a", "b", 2)])
    assert [score for _, score in history_of(store, "a")] == [now]
    assert store.ttl("h:a") > 0


def test_event_schemas_stay_compatible(redpanda):
    stored = schemas.versions(PAYMENTS_SCORED)
    assert stored[-1] == PaymentScored.model_json_schema(), "add the next file in event_schemas"
    schemas.register(PAYMENTS_SCORED, stored)
    schemas.register(PAYMENTS_SCORED, stored)
    breaking = json.loads(json.dumps(stored[-1]))
    # A reader with this schema could not read a stored HOLD.
    breaking["$defs"]["Action"]["enum"].remove("HOLD")
    with pytest.raises(httpx.HTTPStatusError, match="409"):
        schemas.register(PAYMENTS_SCORED, [breaking])
