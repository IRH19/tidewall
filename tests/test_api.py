import asyncio
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import psycopg
import pytest
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from valkey import Valkey

from app import features, policy, telemetry
from app.history import Reader
from app.history_worker import Worker
from app.models import PaymentScored
from app.sim.attacks import start_attacks
from app.sim.normal import start_normal_life
from app.sim.world import DAY, World
from app.simulator import request
from ml.features import play

RISKY = {
    "sender_account": "FAKE-0000001111",
    "receiver_account": "FAKE-0000002222",
    "amount_minor": 850_000,
    "currency": "MYR",
    "initiated_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat(),
    "sender_balance_minor": 1_000_000,
    "receiver_opened_at": (datetime.now(UTC) - timedelta(days=6)).isoformat(),
    "session": {
        "active_call": True,
        "remote_access": True,
        "new_device": False,
        "pasted_account": False,
        "limit_raised": False,
        "name_mismatch": False,
        "seconds_on_screen": 60,
    },
}
QUIET = RISKY | {
    "amount_minor": 1_000,
    "receiver_opened_at": None,
    "session": features.SESSION_FEATURES,
}


@pytest.fixture
def send(client, token):
    headers = {"Authorization": f"Bearer {token('payment-channel')}"}

    def post(body=RISKY, key="key-00000001"):
        return client.post(
            "/v1/payments/score", json=body, headers={**headers, "Idempotency-Key": key}
        )

    return post


@pytest.fixture
def analyst(token):
    return {"Authorization": f"Bearer {token('analyst')}"}


def open_alerts(db, count):
    """Alerts without the queue, for tests of the read side."""
    db.execute(
        """
        WITH d AS (
            INSERT INTO decisions (id, client_id, idempotency_key, request_hash, sender_token,
                sender_last4, receiver_token, receiver_last4, amount_minor, currency,
                initiated_at, features, policy_version, score, action, reasons)
            SELECT gen_random_uuid(), 'c', 'k' || n || random(), '', '', '1111', '', '2222',
                850000, 'MYR', now(), '{}', 1, 100, 'HOLD', '{ACTIVE_CALL}'
            FROM generate_series(1, %s) n RETURNING id)
        INSERT INTO alerts (id, decision_id) SELECT id, id FROM d
        """,
        (count,),
    )
    db.execute("NOTIFY alerts")


def test_every_route_needs_a_token_with_the_right_role(client, token):
    from app.api import app

    routes = [(m, p) for p, item in app.openapi()["paths"].items() for m in item]
    assert len(routes) >= 3
    for method, path in routes:
        assert client.request(method, path).status_code == 401, path
        nobody = {"Authorization": f"Bearer {token('some-other-role')}"}
        assert client.request(method, path, headers=nobody).status_code == 403, path
    undocumented = {r.path for r in app.routes if hasattr(r, "path")} - {p for _, p in routes}
    assert undocumented == {"/healthz"}


def test_rejects_bad_tokens(client, token, signing_key):
    stranger = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    unsigned = jwt.encode({"aud": "api", "realm_access": {"roles": ["analyst"]}}, None, "none")
    for bad in (
        token("analyst", exp=1),
        token("analyst", aud="account"),
        token("analyst", iss="http://evil.test"),
        token("analyst", key=stranger),
        unsigned,
        "nonsense",
    ):
        response = client.get("/v1/alerts", headers={"Authorization": f"Bearer {bad}"})
        assert response.status_code == 401
        assert response.headers["content-type"] == "application/problem+json"


def test_records_the_decision_and_one_event(send, db):
    body = send().json()
    assert body["action"] == "HOLD"
    assert "score" not in body
    row = db.execute("SELECT id::text, score, features FROM decisions").fetchone()
    assert row[:2] == (body["decision_id"], 100)
    assert body["degraded"] is False
    assert row[2]["first_payment_to_payee"] is True
    assert row[2]["share_of_balance"] == 0.85
    assert db.execute("SELECT payload->>'decision_id' FROM outbox").fetchall() == [(row[0],)]


def test_repeated_request_returns_the_first_decision(send, db):
    with ThreadPoolExecutor(8) as threads:
        answers = [r.json() for r in threads.map(lambda _: send(), range(16))]
    assert all(a == answers[0] for a in answers)
    assert db.execute("SELECT count(*) FROM decisions").fetchone() == (1,)
    assert db.execute("SELECT count(*) FROM outbox").fetchone() == (1,)

    assert send({**RISKY, "amount_minor": 1}).status_code == 409


def test_account_numbers_are_not_stored_or_echoed(send, db):
    send()
    for table in ("decisions", "outbox"):
        stored = db.execute(f"SELECT {table}::text FROM {table}").fetchone()[0]  # noqa: S608
        assert "FAKE-000000" not in stored
    bad = send({**RISKY, "sender_account": "FAKE-0000001111 oops", "amount_minor": 1.5})
    assert bad.status_code == 422
    assert "sender_account" in bad.json()["detail"]
    assert "0000001111" not in bad.text


def test_no_decision_without_the_database(send, monkeypatch):
    from app import api

    monkeypatch.setattr(
        api, "pool", type(api.pool)("host=127.0.0.1 port=1", timeout=0.5, open=True)
    )
    response = send()
    api.pool.close()
    assert response.status_code == 503
    assert "decision_id" not in response.json()


def test_valkey_down_is_marked_and_does_not_slow_payments(send, db, monkeypatch):
    from app import api

    # Nothing answers at this address, not even with a refusal.
    monkeypatch.setenv("VALKEY_HOST", "192.0.2.1")
    monkeypatch.setattr(api, "reader", Reader())
    started = time.monotonic()
    answers = [send(QUIET, f"key-{i:08d}").json() for i in range(5)]
    assert time.monotonic() - started < 1
    assert all(a["degraded"] and a["action"] == "ALLOW" for a in answers)
    rows = db.execute("SELECT degraded, features FROM decisions").fetchall()
    assert all(row[0] and row[1]["sent_count_24h"] is None for row in rows)
    assert all(row[1]["share_of_balance"] == 0.001 for row in rows)


def test_history_is_used_again_when_valkey_returns(send, monkeypatch):
    from app import api

    healthy, broken = api.reader.client, Valkey(port=1, socket_connect_timeout=0.05)
    monkeypatch.setattr(api.reader, "client", broken)
    assert send(QUIET).json()["degraded"] is True
    monkeypatch.setattr(api.reader, "client", healthy)
    assert send(QUIET, "key-00000002").json()["degraded"] is True  # still pausing
    monkeypatch.setattr(api.reader, "paused_until", 0)
    assert send(QUIET, "key-00000003").json()["degraded"] is False


def test_a_repeat_gets_the_first_answer_even_if_valkey_fails_in_between(send, monkeypatch):
    from app import api

    first = send().json()
    monkeypatch.setattr(api.reader, "paused_until", time.monotonic() + 60)
    assert send().json() == first
    assert first["degraded"] is False


def test_the_model_decides_and_its_version_is_kept(send, db):
    body = send(QUIET).json()
    assert (body["action"], body["degraded"]) == ("ALLOW", False)
    version, probability = db.execute(
        "SELECT model_version, scam_probability FROM decisions"
    ).fetchone()
    assert version == 1
    assert 0 < probability < 0.01


@pytest.mark.parametrize("problem", ["no file", "too slow"])
def test_without_the_model_the_rules_decide_and_it_is_marked(
    send, db, monkeypatch, tmp_path, problem
):
    from app import api

    if problem == "no file":
        monkeypatch.setattr(api, "scorer", api.Scorer(tmp_path))
    else:
        monkeypatch.setattr(api.scorer, "timeout", 0.01)
        monkeypatch.setattr(api.scorer.models[1], "score", lambda *_: time.sleep(0.2))
    # 70 points warn. For a large payment without the model, that is enough to hold it.
    call = {**QUIET["session"], "active_call": True, "name_mismatch": True}
    large = {**QUIET, "amount_minor": 600_000, "session": call}
    body = send(large).json()
    assert (body["action"], body["degraded"]) == ("HOLD", True)
    row = db.execute("SELECT score, model_version, scam_probability FROM decisions").fetchone()
    assert row == (70, None, None)


def test_mule_risk_is_used_and_kept_with_its_age(send, db):
    from app.api import keyed_hash

    receiver = keyed_hash(QUIET["receiver_account"])
    db.execute(
        "INSERT INTO mule_risks VALUES (%s, 'confirmed', now() - interval '3 days')", (receiver,)
    )
    body = send(QUIET).json()
    assert (body["action"], body["reasons"]) == ("BLOCK", ["CONFIRMED_MULE"])
    band, days = db.execute(
        "SELECT mule_band, date_part('day', created_at - mule_updated_at) FROM decisions"
    ).fetchone()
    assert (band, days) == ("confirmed", 3)


def test_a_policy_counts_from_its_effective_time(send, db):
    strict = {**db.execute("SELECT document FROM policies WHERE version = 1").fetchone()[0]}
    strict |= {"warn_from": 0}
    add = "INSERT INTO policies VALUES (%s, %s, now() + %s::interval)"
    try:
        db.execute(add, (1001, psycopg.types.json.Jsonb(strict), "1 hour"))
        assert send(QUIET).json()["action"] == "ALLOW"
        db.execute(add, (1002, psycopg.types.json.Jsonb(strict), "0 seconds"))
        assert send(QUIET, "key-00000002").json()["action"] == "WARN"
        used = db.execute("SELECT policy_version FROM decisions ORDER BY created_at").fetchall()
        assert used == [(2,), (1002,)]
    finally:
        db.execute("TRUNCATE decisions CASCADE")
        db.execute("DELETE FROM policies WHERE version > 1000")


@pytest.fixture
def worker(client):
    found = Worker()
    found.start()
    return found


def test_live_features_equal_offline_ones_and_decisions_replay(send, db, worker):
    """The whole path: request, tokens, database, worker, Valkey, and back into a decision."""
    from app import api

    world = World(seed=3, people=30, days=20)
    start_normal_life(world)
    start_attacks(world, intensity=60)
    paid = [p for p in world.engine.run() if p.pay.channel == "app"][:250]
    shift = int((time.time() - paid[-1].at) // DAY) * DAY
    for payment in paid:
        body = send(request(payment, shift), f"payment-{payment.id}")
        assert body.status_code == 200, body.text
        assert body.json()["degraded"] is False
        event = {"event_id": body.json()["decision_id"], **body.json()}
        worker.handle(PaymentScored.model_validate(event))

    rows = db.execute(
        """
        SELECT d.idempotency_key, d.features, p.document, d.mule_band, d.degraded, d.score,
               d.action, d.reasons, d.scam_probability
        FROM decisions d JOIN policies p ON p.version = d.policy_version
        """
    ).fetchall()
    stored = {row[0]: row[1:] for row in rows}
    named = [
        (
            f"{p.id:012d}",
            features.Payment(
                at=(p.at + shift) * 1_000,
                sender=p.pay.sender.id,
                receiver=p.pay.receiver.id,
                amount_minor=p.pay.amount_minor,
                currency=p.pay.sender.currency,
                sender_balance_minor=p.balance_before,
                sender_opened_at=(p.pay.sender.opened_at + shift) * 1_000,
                receiver_opened_at=(p.pay.receiver.opened_at + shift) * 1_000,
                session=request(p, shift)["session"],
            ),
        )
        for p in paid
    ]
    assert len({row[5] for row in stored.values()}) > 1  # not only ALLOW
    for payment, offline in zip(paid, play(named), strict=True):
        live, document, band, degraded, *outcome, probability = stored[f"payment-{payment.id}"]
        assert live == offline
        used = policy.Policy.model_validate(document)
        model = api.scorer.models[used.model.version]
        scam = model.score(live, used.model.warn_from)
        assert scam.probability == probability
        again = policy.decide(used, live, policy.MuleBand(band), degraded, scam)
        assert list(again) == outcome


def test_too_many_requests(send, monkeypatch, db):
    from app import api

    monkeypatch.setattr(api, "PAYMENTS_PER_SECOND", 2)
    statuses = [send(QUIET, f"key-{i:08d}").status_code for i in range(12)]
    assert 429 in statuses
    assert db.execute("SELECT count(*) FROM decisions").fetchone() == (statuses.count(200),)


def test_large_requests_are_refused(client, token):
    headers = {
        "Authorization": f"Bearer {token('payment-channel')}",
        "Idempotency-Key": "key-00000001",
        "Content-Type": "application/json",
    }
    sized = client.post("/v1/payments/score", content=b" " * 20_000, headers=headers)
    unsized = client.post("/v1/payments/score", content=iter([b" " * 9_000] * 3), headers=headers)
    assert (sized.status_code, unsized.status_code) == (413, 413)
    assert sized.headers["content-type"] == "application/problem+json"


@pytest.mark.parametrize(
    "change",
    [
        {"receiver_account": RISKY["sender_account"]},
        {"initiated_at": "2020-01-01T00:00:00Z"},
        {"initiated_at": (datetime.now(UTC) + timedelta(days=1)).isoformat()},
        {"initiated_at": "2026-12-29T10:00:00"},
        {"nationality": "MY"},
    ],
)
def test_impossible_payments_are_refused(send, change):
    assert send({**RISKY, **change}).status_code == 422


@pytest.fixture
def spans(service_db, monkeypatch):
    """Everything the API would send to the tracing backend. Set up before the API starts."""
    from app import api

    monkeypatch.delenv("OTEL_SDK_DISABLED")  # read when a provider is made
    exporter, provider = InMemorySpanExporter(), TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(telemetry, "tracer", provider.get_tracer("test"))
    PsycopgInstrumentor().instrument(tracer_provider=provider)
    FastAPIInstrumentor.instrument_app(api.app, tracer_provider=provider)
    api.app.middleware_stack = None  # built again on the first request
    yield exporter
    FastAPIInstrumentor.uninstrument_app(api.app)
    PsycopgInstrumentor().uninstrument()


def test_no_account_number_in_logs_traces_or_kafka(spans, send, db, caplog, monkeypatch):
    from app import api

    with caplog.at_level(logging.DEBUG):
        send()
        send({**RISKY, "amount_minor": 1})
        send({**RISKY, "amount_minor": -1}, "key-00000003")
        monkeypatch.setattr(api.reader, "client", Valkey(port=1))
        send(key="key-00000004")
    traces = "".join(span.to_json() for span in spans.get_finished_spans())
    for expected in ("read history", "scam model", "INSERT", "POST /v1/payments/score"):
        assert expected in traces
    events = db.execute("SELECT string_agg(outbox::text, '') FROM outbox").fetchone()[0]
    for account in (RISKY["sender_account"], RISKY["receiver_account"]):
        digits = account.removeprefix("FAKE-")
        for place in (caplog.text, traces, events):
            assert digits not in place


def test_alert_pages(client, analyst, db):
    open_alerts(db, 5)
    first = client.get("/v1/alerts?limit=3", headers=analyst).json()
    assert [a["seq"] for a in first["items"]] == [5, 4, 3]
    rest = client.get(f"/v1/alerts?limit=3&before={first['next_cursor']}", headers=analyst).json()
    assert [a["seq"] for a in rest["items"]] == [2, 1]
    assert rest["next_cursor"] is None


@pytest.fixture
def server(client):
    """The test client cannot read an endless response, so this is a real server on the same app."""
    from app import api

    config = uvicorn.Config(api.app, port=0, lifespan="off", log_level="warning")
    server = uvicorn.Server(config)
    # The listener needs the loop that serves the streams.
    stop = threading.Event()

    async def serve():
        loop = asyncio.get_running_loop()
        listener = threading.Thread(target=api.listen_for_alerts, args=(loop, stop))
        listener.start()
        await server.serve()
        stop.set()
        await asyncio.to_thread(listener.join)

    thread = threading.Thread(target=lambda: asyncio.run(serve()))
    thread.start()
    while not server.started:
        thread.join(0.05)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join()


def test_stream_resumes_wakes_up_and_ends_with_the_token(server, db, token):
    open_alerts(db, 3)
    headers = {"Authorization": f"Bearer {token('analyst', exp=int(time.time()) + 3)}"}
    ids, lines, opened, arrived = [], [], 0.0, None
    url = f"{server}/v1/alerts/stream?after=2"
    with httpx.stream("GET", url, headers=headers, timeout=20) as response:
        for line in response.iter_lines():
            lines.append(line)
            if line == "event: ready":
                opened = time.monotonic()
                open_alerts(db, 1)
            if line.startswith("id: "):
                ids.append(int(line[4:]))
                arrived = time.monotonic() - opened
    assert ids == [3, 4]
    assert lines[lines.index("event: ready") + 1] == "data: 3"
    assert arrived < 2


def test_stream_sends_a_long_backlog_at_once(server, db, token):
    open_alerts(db, 250)
    headers = {"Authorization": f"Bearer {token('analyst')}"}
    ids, started = [], time.monotonic()
    with httpx.stream("GET", f"{server}/v1/alerts/stream", headers=headers, timeout=20) as response:
        for line in response.iter_lines():
            if line.startswith("id: "):
                ids.append(int(line[4:]))
            if line == "event: ready":
                break
    assert ids == list(range(1, 251))
    assert time.monotonic() - started < 5


def test_service_role_cannot_change_history(send):
    send()
    with psycopg.connect(autocommit=True) as conn:
        for statement in (
            "UPDATE decisions SET action = 'ALLOW'",
            "DELETE FROM decisions",
            "DELETE FROM alerts",
            "UPDATE outbox SET payload = '{}'",
            "UPDATE policies SET document = '{}'",
            "INSERT INTO mule_risks VALUES ('x', 'confirmed')",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(statement)
