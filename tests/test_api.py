import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import jwt
import psycopg
import pytest
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa

RISKY = {
    "sender_account": "FAKE-0000001111",
    "receiver_account": "FAKE-0000002222",
    "amount_minor": 850_000,
    "currency": "MYR",
    "session": {"active_call": True, "remote_access": True},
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
            INSERT INTO decisions SELECT gen_random_uuid(), 'c', 'k' || n || random(), '', '',
                '1111', '', '2222', 850000, 'MYR', '{}', 'r', 100, 'HOLD', '{LARGE_AMOUNT}'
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
    assert row[2]["first_payment_to_payee"] is True
    assert db.execute("SELECT payload->>'decision_id' FROM outbox").fetchall() == [(row[0],)]

    again = send(key="key-00000002").json()
    assert "FIRST_PAYMENT_TO_PAYEE" not in again["reasons"]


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
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(statement)
