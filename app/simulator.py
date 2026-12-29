"""Sends fictional payments through the scoring API: a few samples, or a whole live world."""

import argparse
import json
import os
import random
import time
from collections import Counter
from collections.abc import Iterator
from uuid import uuid4

import httpx
from opentelemetry import trace
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

from app import telemetry
from app.sim.attacks import start_attacks
from app.sim.engine import Payment
from app.sim.normal import start_normal_life
from app.sim.world import World

LIVE_PEOPLE = 400
# Far more scams than in the data set, so that a short run shows some.
LIVE_INTENSITY = 12


def account(rng: random.Random) -> str:
    return f"FAKE-{rng.randrange(10**10):010d}"


def sample(rng: random.Random, risky: bool) -> dict:
    """One payment whose outcome is known, to check that the stack works."""
    return {
        "sender_account": account(rng),
        "receiver_account": account(rng),
        "amount_minor": rng.randrange(500_000, 2_000_000) if risky else rng.randrange(500, 20_000),
        "currency": "MYR",
        "session": {"active_call": risky, "remote_access": risky},
    }


def live(world: World) -> Iterator[Payment]:
    """What customers send from the app, in order. The model never sees `truth`."""
    start_normal_life(world)
    start_attacks(world, LIVE_INTENSITY)
    # shortcut: the world goes on as if every payment went through, until Phase 7 can hold money.
    return (payment for payment in world.engine.run() if payment.pay.channel == "app")


def request(payment: Payment) -> dict:
    pay = payment.pay
    return {
        "sender_account": pay.sender.id,
        "receiver_account": pay.receiver.id,
        "amount_minor": pay.amount_minor,
        "currency": pay.sender.currency,
        "session": {
            "active_call": pay.session.active_call,
            "remote_access": pay.session.remote_access,
        },
    }


def send(client: httpx.Client, body: dict) -> dict:
    with telemetry.tracer.start_as_current_span("simulated payment") as span:
        response = client.post(
            f"{os.environ['API_URL']}/v1/payments/score",
            json=body,
            headers={"Idempotency-Key": str(uuid4())},
        )
        response.raise_for_status()
        trace_id = trace.format_trace_id(span.get_span_context().trace_id)
        return {**response.json(), "trace_id": trace_id}


def sign_in(client: httpx.Client) -> float:
    """Returns the time at which to sign in again."""
    token = client.post(
        os.environ["OIDC_TOKEN_URL"],
        data={"grant_type": "client_credentials"},
        auth=(os.environ["OIDC_CLIENT_ID"], os.environ["OIDC_CLIENT_SECRET"]),
    )
    token.raise_for_status()
    client.headers["Authorization"] = f"Bearer {token.json()['access_token']}"
    return time.monotonic() + token.json()["expires_in"] / 2


def run_live(client: httpx.Client, seed: int, seconds: float, speed: float) -> None:
    world = World(seed, LIVE_PEOPLE)
    began, sign_in_again = time.monotonic(), sign_in(client)
    actions, truths, late = Counter(), Counter(), 0.0
    for payment in live(world):
        due = (payment.at - world.start) / speed
        if due > seconds:
            break
        behind = time.monotonic() - began - due
        late = max(late, behind)
        time.sleep(max(0.0, -behind))
        if time.monotonic() > sign_in_again:
            sign_in_again = sign_in(client)
        actions[send(client, request(payment))["action"]] += 1
        truths[payment.pay.truth.kind] += 1
    summary = {"seed": seed, "actions": actions, "truth": truths, "most_seconds_behind": late}
    print(json.dumps(summary, default=str))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=1, help="how many samples to send")
    parser.add_argument("--ordinary", action="store_true", help="send samples that are allowed")
    parser.add_argument("--live", type=float, metavar="SECONDS", help="run a whole world instead")
    parser.add_argument("--speed", type=float, default=3_600, help="simulated seconds per second")
    parser.add_argument("--seed", type=int, help="the same seed gives the same world")
    args = parser.parse_args()
    if args.speed <= 0:
        parser.error("--speed must be above 0")

    telemetry.setup()
    HTTPXClientInstrumentor().instrument()
    rng = random.SystemRandom()
    with httpx.Client(timeout=10) as client:
        if args.live:
            seed = rng.randrange(10**6) if args.seed is None else args.seed
            run_live(client, seed, args.live, args.speed)
            return
        sign_in(client)
        for _ in range(args.count):
            print(json.dumps(send(client, sample(rng, risky=not args.ordinary))))


if __name__ == "__main__":
    main()
