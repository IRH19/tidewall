"""Recent transfers per account in Valkey, for the live features.

Writing a transfer twice, late or in any order leaves the same history. If Valkey was emptied, the
marker is gone too, so nobody mistakes "no data" for "no earlier payments".
"""

import os
import time
from collections.abc import Iterable
from typing import NamedTuple

import valkey
from valkey.backoff import NoBackoff
from valkey.retry import Retry

from app.features import DAY, HISTORY_DAYS, HISTORY_LIMIT, Entry, History

READY = "history:ready"
# A late payment may be HISTORY_DAYS old and still look back HISTORY_DAYS.
KEEP_DAYS = 2 * HISTORY_DAYS + 1
# shortcut: payees are forgotten after 400 days without a payment, until real retention rules exist.
PAYEE_DAYS = 400
TIMEOUT_SECONDS = 0.05
PAUSE_SECONDS = 1.0


class Transfer(NamedTuple):
    id: str
    at: int
    sender: str
    receiver: str
    amount_minor: int


class NotReadyError(valkey.ValkeyError):
    """Valkey answers but holds no history. The worker must fill it first."""


def short(token: str) -> str:
    """64 bits of an account token: enough to tell accounts apart, and smaller to keep."""
    return token[:16]


def entries(transfer: Transfer) -> tuple[Entry, Entry]:
    """The transfer as its sender and as its receiver see it."""
    _, at, sender, receiver, amount = transfer
    return (
        Entry(at, f"o:{receiver}:{amount}:{transfer.id}", False, receiver, amount),
        Entry(at, f"i:{sender}:{amount}:{transfer.id}", True, sender, amount),
    )


def parse(member: str, score: float) -> Entry:
    direction, other, amount, _ = member.split(":")
    return Entry(int(score), member, direction == "i", other, int(amount))


def connect(timeout: float) -> valkey.Valkey:
    return valkey.Valkey(
        host=os.environ.get("VALKEY_HOST", "localhost"),
        port=int(os.environ.get("VALKEY_PORT", "6379")),
        password=os.environ.get("VALKEY_PASSWORD"),
        socket_timeout=timeout,
        socket_connect_timeout=timeout,
        retry=Retry(NoBackoff(), 0),
        decode_responses=True,
    )


class Reader:
    """The API's side. It never raises: without Valkey there is no history, and no waiting."""

    def __init__(self) -> None:
        self.client = connect(TIMEOUT_SECONDS)
        self.paused_until = 0.0

    def read(self, sender: str, receiver: str, at: int, client: str) -> tuple[History | None, int]:
        """The history, and how many requests this client has sent in the current second."""
        if time.monotonic() < self.paused_until:
            return None, 0
        rate = f"rate:{client}:{int(time.time())}"
        window = {"start": f"({at}", "end": at - HISTORY_DAYS * DAY, "desc": True}
        window |= {"byscore": True, "offset": 0, "num": HISTORY_LIMIT, "withscores": True}
        try:
            with self.client.pipeline(transaction=False) as pipe:
                pipe.incr(rate).expire(rate, 5)
                pipe.exists(READY)
                pipe.zrange(f"h:{sender}", **window)
                pipe.zrange(f"h:{receiver}", **window)
                pipe.zscore(f"p:{sender}", receiver)
                requests, _, ready, sent, received, first = pipe.execute()
        except (valkey.ValkeyError, OSError):
            self.paused_until = time.monotonic() + PAUSE_SECONDS
            return None, 0
        if not ready:
            return None, requests
        sides = ([parse(*pair) for pair in reversed(side)] for side in (sent, received))
        return History(*sides, first_paid=None if first is None else int(first)), requests


def write(client: valkey.Valkey, transfers: Iterable[Transfer], *, filling: bool = False) -> None:
    """Adds transfers. Raises NotReadyError when the history was lost, unless it is being filled."""
    oldest = int(time.time() * 1_000) - KEEP_DAYS * DAY
    with client.pipeline(transaction=True) as pipe:
        for transfer in transfers:
            sides = zip((transfer.sender, transfer.receiver), entries(transfer), strict=True)
            for account, entry in sides:
                pipe.zadd(f"h:{account}", {entry.key: entry.at})
                pipe.zremrangebyscore(f"h:{account}", "-inf", oldest)
                pipe.expire(f"h:{account}", KEEP_DAYS * 86_400)
            # Keeps the earliest time, whatever the order of arrival.
            pipe.zadd(f"p:{transfer.sender}", {transfer.receiver: transfer.at}, lt=True)
            pipe.expire(f"p:{transfer.sender}", PAYEE_DAYS * 86_400)
        pipe.exists(READY)
        ready = pipe.execute()[-1]
    if not (ready or filling):
        raise NotReadyError
