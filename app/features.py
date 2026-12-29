"""Every feature, defined once. The live API and offline training both call `compute`.

A feature may use only what happened before the payment. Times are in milliseconds since 1970, and
account names are short tokens. Session values are simulated in this project.
"""

import math
from bisect import bisect_left
from dataclasses import dataclass
from statistics import median
from typing import NamedTuple

# Stored with every decision. Change it when a feature changes its meaning.
FEATURE_VERSION = 1
MINUTE, HOUR, DAY = 60_000, 3_600_000, 86_400_000
UTC_OFFSET = 8 * HOUR  # Malaysia and Singapore
# History is an account's latest transfers. Both limits are part of what the features mean.
HISTORY_DAYS = 30
HISTORY_LIMIT = 200
WINDOWS = {"5m": 5 * MINUTE, "1h": HOUR, "24h": DAY, "7d": 7 * DAY}
# With fewer payments than this, nobody can say what is usual for a customer.
USUAL_FROM = 3


class Entry(NamedTuple):
    """One transfer, as one of its two accounts sees it."""

    at: int
    key: str  # settles the order of transfers in the same millisecond
    incoming: bool
    other: str
    amount: int


@dataclass(frozen=True, slots=True)
class Payment:
    at: int
    sender: str
    receiver: str
    amount_minor: int
    currency: str
    sender_balance_minor: int
    sender_opened_at: int | None
    receiver_opened_at: int | None
    session: dict


@dataclass(frozen=True, slots=True)
class History:
    sender: list[Entry]
    receiver: list[Entry]
    first_paid: int | None  # when the sender first paid this receiver


def recent(entries: list[Entry], at: int) -> list[Entry]:
    """The history that counts for a payment at this time. `entries` must be sorted."""
    until = bisect_left(entries, at, key=lambda e: e.at)
    since = bisect_left(entries, at - HISTORY_DAYS * DAY, hi=until, key=lambda e: e.at)
    return entries[max(since, until - HISTORY_LIMIT) : until]


def compute(payment: Payment, history: History | None) -> dict:
    """All features of one payment. Without history, everything that needs it is None."""
    at, amount = payment.at, payment.amount_minor
    balance = payment.sender_balance_minor
    values = {
        "amount_minor": amount,
        "currency": payment.currency,
        "share_of_balance": amount / balance if balance > 0 else None,
        "hour": local_hour(at),
        "sender_age_days": age(at, payment.sender_opened_at),
        "receiver_age_days": age(at, payment.receiver_opened_at),
        **payment.session,
    }
    if history is None:
        return values | dict.fromkeys(HISTORY_FEATURES)
    return values | from_history(payment, history)


def from_history(payment: Payment, history: History) -> dict:
    at = payment.at
    known = history.first_paid is not None and history.first_paid < at
    sender, receiver = recent(history.sender, at), recent(history.receiver, at)
    sent = [e for e in sender if not e.incoming]
    received = [e for e in receiver if e.incoming]
    passed_on = [e for e in receiver if not e.incoming]

    values = {
        "first_payment_to_payee": not known,
        "payee_age_days": age(at, history.first_paid) if known else None,
        "amount_vs_usual": None,
        "hours_from_usual": None,
    }
    if len(sent) >= USUAL_FROM:
        values["amount_vs_usual"] = payment.amount_minor / median(e.amount for e in sent)
        values["hours_from_usual"] = hours_apart(
            local_hour(at), usual_hour([local_hour(e.at) for e in sent])
        )
    for name, length in WINDOWS.items():
        for side, entries in (("sent", sent), ("received", received)):
            amounts = [e.amount for e in entries if e.at >= at - length]
            values[f"{side}_count_{name}"] = len(amounts)
            values[f"{side}_sum_{name}"] = sum(amounts)

    today = {e.other for e in received if e.at >= at - DAY}
    earlier = {e.other for e in received if e.at < at - DAY}
    week = [e for e in received if e.at >= at - 7 * DAY]
    received_week = sum(e.amount for e in week)
    sent_week = sum(e.amount for e in passed_on if e.at >= at - 7 * DAY)
    left = [e.at for e in passed_on]
    stays = [left[i] - e.at for e in week if (i := bisect_left(left, e.at)) < len(left)]
    return values | {
        "receiver_senders_24h": len(today),
        "receiver_new_payers_24h": len(today - earlier - {payment.sender}),
        "receiver_passed_on_7d": sent_week / received_week if received_week else None,
        "receiver_hold_minutes": median(stays) / MINUTE if stays else None,
        "receiver_round_share": (
            sum(e.amount % 1_000 == 0 for e in received) / len(received) if received else None
        ),
        "receiver_idle_days": age(at, receiver[-1].at) if receiver else None,
    }


def age(at: int, since: int | None) -> float | None:
    return None if since is None else max(0, at - since) / DAY


def local_hour(at: int) -> float:
    return (at + UTC_OFFSET) % DAY / HOUR


def usual_hour(hours: list[float]) -> float:
    """The middle of a set of hours on a clock, where 23 and 1 meet at midnight."""
    angles = [hour * math.tau / 24 for hour in hours]
    # fsum does not depend on the order of the hours.
    x, y = math.fsum(map(math.cos, angles)), math.fsum(map(math.sin, angles))
    return math.atan2(y, x) * 24 / math.tau % 24


def hours_apart(a: float, b: float) -> float:
    gap = abs(a - b) % 24
    return min(gap, 24 - gap)


SESSION_FEATURES = {
    "active_call": False,
    "remote_access": False,
    "new_device": False,
    "pasted_account": False,
    "limit_raised": False,
    "name_mismatch": False,
    "seconds_on_screen": 0,
}
_BLANK = Payment(0, "", "", 1, "MYR", 1, None, None, SESSION_FEATURES)
HISTORY_FEATURES = tuple(from_history(_BLANK, History([], [], None)))
NAMES = tuple(compute(_BLANK, None))
