"""Sends one fictional payment, or several, through the scoring API."""

# shortcut: one risky and one ordinary payment shape, replaced by the full simulator in Phase 2.
import argparse
import json
import os
import random
from uuid import uuid4

import httpx
from opentelemetry import trace
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

from app import telemetry


def account(rng: random.Random) -> str:
    return f"FAKE-{rng.randrange(10**10):010d}"


def payment(rng: random.Random, risky: bool) -> dict:
    return {
        "sender_account": account(rng),
        "receiver_account": account(rng),
        "amount_minor": rng.randrange(500_000, 2_000_000) if risky else rng.randrange(500, 20_000),
        "currency": "MYR",
        "session": {"active_call": risky, "remote_access": risky},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--ordinary", action="store_true", help="send payments that are allowed")
    args = parser.parse_args()

    telemetry.setup()
    HTTPXClientInstrumentor().instrument()
    rng = random.SystemRandom()
    with httpx.Client(timeout=10) as client:
        token = client.post(
            os.environ["OIDC_TOKEN_URL"],
            data={"grant_type": "client_credentials"},
            auth=(os.environ["OIDC_CLIENT_ID"], os.environ["OIDC_CLIENT_SECRET"]),
        )
        token.raise_for_status()
        client.headers["Authorization"] = f"Bearer {token.json()['access_token']}"
        for _ in range(args.count):
            with telemetry.tracer.start_as_current_span("simulated payment") as span:
                response = client.post(
                    f"{os.environ['API_URL']}/v1/payments/score",
                    json=payment(rng, risky=not args.ordinary),
                    headers={"Idempotency-Key": str(uuid4())},
                )
                response.raise_for_status()
                trace_id = trace.format_trace_id(span.get_span_context().trace_id)
                print(json.dumps({**response.json(), "trace_id": trace_id}))


if __name__ == "__main__":
    main()
