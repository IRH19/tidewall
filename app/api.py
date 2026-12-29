"""Scoring API. Connects to PostgreSQL with the standard PG* environment variables."""

import asyncio
import hmac
import logging
import os
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Annotated
from uuid import uuid4

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor
from psycopg.rows import class_row, dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool, PoolTimeout
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import features, policy, telemetry
from app.auth import Caller, require
from app.history import Reader, short
from app.models import (
    PAYMENTS_SCORED,
    Alert,
    AlertPage,
    Decision,
    PaymentRequest,
    PaymentScored,
    Problem,
)
from app.scam_model import Scorer

log = logging.getLogger("app.api")
# A stream also checks for new alerts on this interval, in case a wake-up was lost.
STREAM_RECHECK_SECONDS = 10
STREAM_BATCH = 100
# Per client. The load target is a burst of 500 payments per second.
PAYMENTS_PER_SECOND = 1_000
# The largest valid payment is well below 2 KB.
MAX_BODY_BYTES = 16_384
MAX_CONNECTIONS = 200
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

pool = ConnectionPool(open=False, min_size=2, max_size=10, timeout=2)
reader = Reader()
scorer = Scorer()
wakeups: set[asyncio.Event] = set()


def listen_for_alerts(loop: asyncio.AbstractEventLoop, stop: threading.Event) -> None:
    """Wake every open stream when a worker commits an alert."""

    def wake_all() -> None:
        for event in wakeups:
            event.set()

    while not stop.is_set():
        try:
            with psycopg.connect(autocommit=True) as conn:
                conn.execute("LISTEN alerts")
                while not stop.is_set():
                    for _ in conn.notifies(timeout=1):
                        loop.call_soon_threadsafe(wake_all)
        except psycopg.OperationalError:
            log.warning("lost the alert listener connection, retrying")
            stop.wait(1)


@asynccontextmanager
async def lifespan(_: FastAPI):
    pool.open()
    stop = threading.Event()
    listener = threading.Thread(
        target=listen_for_alerts, args=(asyncio.get_running_loop(), stop), daemon=True
    )
    listener.start()
    yield
    stop.set()
    await run_in_threadpool(listener.join, 3)
    pool.close()


PROBLEM = {"content": {"application/problem+json": {"schema": Problem.model_json_schema()}}}
app = FastAPI(
    title="Scoring API",
    version="1",
    lifespan=lifespan,
    # The schema is exported by scripts/export_openapi.py, so no route is open without a role.
    openapi_url=None,
    responses={401: PROBLEM, 403: PROBLEM, 422: PROBLEM, 503: PROBLEM},
)


class BodyLimit:
    """Stops reading a request that is too large, also when it does not say how large it is."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        size = 0

        async def limited() -> Message:
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > MAX_BODY_BYTES:
                raise HTTPException(413, f"The request is larger than {MAX_BODY_BYTES} bytes.")
            return message

        await self.app(scope, limited, send)


app.add_middleware(BodyLimit)


def problem(status: int, detail: str | None, headers: dict | None = None) -> JSONResponse:
    body = Problem(title=HTTPStatus(status).phrase, status=status, detail=detail)
    return JSONResponse(
        body.model_dump(), status, headers=headers, media_type="application/problem+json"
    )


@app.exception_handler(StarletteHTTPException)
async def http_problem(_: Request, error: StarletteHTTPException) -> JSONResponse:
    return problem(error.status_code, error.detail, error.headers)


@app.exception_handler(RequestValidationError)
async def validation_problem(_: Request, error: RequestValidationError) -> JSONResponse:
    # Names the fields only. The values may hold account numbers.
    fields = (f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors())
    return problem(422, "; ".join(fields))


@app.exception_handler(psycopg.OperationalError)
@app.exception_handler(PoolTimeout)
async def database_problem(_: Request, __: Exception) -> JSONResponse:
    log.error("database unavailable")
    return problem(503, "The database cannot be reached. Try again with the same Idempotency-Key.")


def keyed_hash(value: str) -> str:
    return hmac.new(os.environ["ACCOUNT_TOKEN_KEY"].encode(), value.encode(), "sha256").hexdigest()


def milliseconds(time: datetime | None) -> int | None:
    return None if time is None else (time - EPOCH) // timedelta(milliseconds=1)


@app.get("/healthz", include_in_schema=False)
def healthz() -> dict:
    with pool.connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}


INSERT_DECISION = """
    INSERT INTO decisions (id, client_id, idempotency_key, request_hash,
        sender_token, sender_last4, receiver_token, receiver_last4,
        amount_minor, currency, initiated_at, features, feature_version, policy_version,
        mule_band, mule_updated_at, model_version, scam_probability, degraded, score, action,
        reasons)
    VALUES (%(id)s, %(client_id)s, %(idempotency_key)s, %(request_hash)s,
        %(sender_token)s, %(sender_last4)s, %(receiver_token)s, %(receiver_last4)s,
        %(amount_minor)s, %(currency)s, %(initiated_at)s, %(features)s, %(feature_version)s,
        %(policy_version)s, %(mule_band)s, %(mule_updated_at)s, %(model_version)s,
        %(scam_probability)s, %(degraded)s, %(score)s, %(action)s, %(reasons)s)
    ON CONFLICT (client_id, idempotency_key) DO NOTHING
"""


@app.post(
    "/v1/payments/score",
    responses={409: PROBLEM, 413: PROBLEM, 429: PROBLEM},
)
def score_payment(
    payment: PaymentRequest,
    idempotency_key: Annotated[str, Header(min_length=8, max_length=100)],
    caller: Annotated[Caller, Depends(require("payment-channel"))],
) -> Decision:
    sender = keyed_hash(payment.sender_account)
    receiver = keyed_hash(payment.receiver_account)
    request_hash = keyed_hash(payment.model_dump_json())
    decision_id, event_id = uuid4(), uuid4()

    at = milliseconds(payment.initiated_at)
    with telemetry.tracer.start_as_current_span("read history"):
        history, requests = reader.read(short(sender), short(receiver), at, caller.client_id)
    if requests > PAYMENTS_PER_SECOND:
        raise HTTPException(429, "Too many requests. Try again in a second.", {"Retry-After": "1"})
    values = features.compute(
        features.Payment(
            at=at,
            sender=short(sender),
            receiver=short(receiver),
            amount_minor=payment.amount_minor,
            currency=payment.currency,
            sender_balance_minor=payment.sender_balance_minor,
            sender_opened_at=milliseconds(payment.sender_opened_at),
            receiver_opened_at=milliseconds(payment.receiver_opened_at),
            session=payment.session.model_dump(),
        ),
        history,
    )

    with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        context = policy.load(cur, receiver)
        model, scam = context.policy.model, None
        # The model learned with history. Without it, the rules decide.
        if model and history is not None:
            with telemetry.tracer.start_as_current_span("scam model"):
                scam = scorer.score(model.version, model.sha256, values, model.warn_from)
        degraded = history is None or (model is not None and scam is None)
        score, action, reasons = policy.decide(context.policy, values, context.mule, degraded, scam)
        decision = {
            "id": decision_id,
            "client_id": caller.client_id,
            "idempotency_key": idempotency_key,
            "request_hash": request_hash,
            "sender_token": sender,
            "sender_last4": payment.sender_account[-4:],
            "receiver_token": receiver,
            "receiver_last4": payment.receiver_account[-4:],
            "amount_minor": payment.amount_minor,
            "currency": payment.currency,
            "initiated_at": payment.initiated_at,
            "features": Jsonb(values),
            "feature_version": features.FEATURE_VERSION,
            "policy_version": context.version,
            "mule_band": context.mule,
            "mule_updated_at": context.mule_updated_at,
            "model_version": model.version if scam else None,
            "scam_probability": scam.probability if scam else None,
            "degraded": degraded,
            "score": score,
            "action": action,
            "reasons": reasons,
        }
        inserted = cur.execute(INSERT_DECISION, decision).rowcount
        if not inserted:
            original = cur.execute(
                """
                SELECT id AS decision_id, action, reasons, degraded, request_hash
                FROM decisions WHERE client_id = %s AND idempotency_key = %s
                """,
                (caller.client_id, idempotency_key),
            ).fetchone()
            if original.pop("request_hash") != request_hash:
                raise HTTPException(409, "This Idempotency-Key was used for a different payment.")
            return Decision(**original)

        event = PaymentScored(event_id=event_id, decision_id=decision_id, action=action)
        cur.execute(
            """
            INSERT INTO outbox (event_id, topic, key, payload, traceparent)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                event_id,
                PAYMENTS_SCORED,
                receiver,
                Jsonb(event.model_dump(mode="json")),
                telemetry.current_traceparent(),
            ),
        )
    return Decision(decision_id=decision_id, action=action, reasons=reasons, degraded=degraded)


@app.get("/v1/alerts", dependencies=[Depends(require("analyst"))])
def list_alerts(
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> AlertPage:
    with pool.connection() as conn, conn.cursor(row_factory=class_row(Alert)) as cur:
        items = cur.execute(
            """
            SELECT a.seq, a.id, a.decision_id, a.opened_at, d.action, d.reasons, d.degraded,
                   d.amount_minor, d.currency, d.sender_last4, d.receiver_last4
            FROM alerts a JOIN decisions d ON d.id = a.decision_id
            WHERE %(before)s::bigint IS NULL OR a.seq < %(before)s
            ORDER BY a.seq DESC LIMIT %(limit)s
            """,
            {"before": before, "limit": limit + 1},
        ).fetchall()
    more = len(items) > limit
    return AlertPage(items=items[:limit], next_cursor=items[limit - 1].seq if more else None)


def alerts_after(seq: int) -> list[tuple[Alert, str | None]]:
    with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            """
            SELECT a.seq, a.id, a.decision_id, a.opened_at, d.action, d.reasons, a.traceparent,
                   d.degraded, d.amount_minor, d.currency, d.sender_last4, d.receiver_last4
            FROM alerts a JOIN decisions d ON d.id = a.decision_id
            WHERE a.seq > %s ORDER BY a.seq LIMIT %s
            """,
            (seq, STREAM_BATCH),
        ).fetchall()
    return [(Alert(**row), row["traceparent"]) for row in rows]


@app.get("/v1/alerts/stream", response_class=EventSourceResponse)
async def stream_alerts(
    caller: Annotated[Caller, Depends(require("analyst"))],
    after: Annotated[int, Query(ge=0)] = 0,
    last_event_id: Annotated[int | None, Header(ge=0)] = None,
) -> AsyncIterator[Alert]:
    """New alerts as they open. Ends when the token expires, so the browser signs in again."""
    seq = max(after, last_event_id or 0)
    wake = asyncio.Event()
    wakeups.add(wake)
    ready = False
    try:
        while (left := caller.expires_at - time.time()) > 0:
            wake.clear()
            batch = await run_in_threadpool(alerts_after, seq)
            for alert, traceparent in batch:
                seq = alert.seq
                span = telemetry.tracer.start_span(
                    "alert push", context=telemetry.context_from(traceparent)
                )
                yield ServerSentEvent(data=alert, id=str(seq))
                span.end()
            if len(batch) == STREAM_BATCH:
                continue
            if not ready:
                ready = True
                # Browsers ignore an event without data.
                yield ServerSentEvent(event="ready", data=seq, retry=500)
            try:
                await asyncio.wait_for(wake.wait(), min(left, STREAM_RECHECK_SECONDS))
            except TimeoutError:
                continue
    finally:
        wakeups.discard(wake)


def instrument() -> None:
    telemetry.setup()
    PsycopgInstrumentor().instrument()
    FastAPIInstrumentor.instrument_app(
        app, excluded_urls="healthz", exclude_spans=["receive", "send"]
    )


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    instrument()
    uvicorn.run(
        app,
        host="0.0.0.0",  # noqa: S104
        port=8000,
        access_log=False,
        timeout_graceful_shutdown=3,
        limit_concurrency=MAX_CONNECTIONS,
    )
