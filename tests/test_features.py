"""The shared features: windows, point in time, and the same values offline and live."""

import random
from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app import history
from app.features import (
    DAY,
    HISTORY_DAYS,
    HISTORY_LIMIT,
    HOUR,
    MINUTE,
    SESSION_FEATURES,
    History,
    Payment,
    compute,
    recent,
)
from app.history import Reader, Transfer, short
from app.sim.attacks import start_attacks
from app.sim.normal import start_normal_life
from app.sim.world import World
from ml.features import Past, play

NOW = 1_780_000_000_000
PAYMENT = Payment(NOW, "me", "you", 1_000, "MYR", 4_000, None, NOW - 6 * DAY, SESSION_FEATURES)


def past(*transfers: tuple) -> Past:
    result = Past()
    for i, (at, sender, receiver, amount) in enumerate(transfers):
        result.add(Transfer(str(i), at, sender, receiver, amount))
    return result


def features(*transfers: tuple, payment=PAYMENT) -> dict:
    return compute(payment, past(*transfers).before(payment))


def test_windows_include_their_start_and_exclude_the_payment_itself():
    values = features(
        (NOW - 5 * MINUTE - 1, "me", "a", 1),
        (NOW - 5 * MINUTE, "me", "b", 10),
        (NOW - 1, "me", "c", 100),
        (NOW, "me", "d", 1_000),
    )
    assert (values["sent_count_5m"], values["sent_sum_5m"]) == (2, 110)
    assert (values["sent_count_1h"], values["sent_sum_1h"]) == (3, 111)


def test_payee_and_receiver_history():
    values = features(
        (NOW - 10 * DAY, "me", "you", 5_000),
        (NOW - 9 * DAY, "old friend", "you", 5_000),
        (NOW - 3 * HOUR, "old friend", "you", 5_000),
        (NOW - 2 * HOUR, "stranger", "you", 5_050),
        (NOW - 1 * HOUR, "you", "elsewhere", 10_050),
    )
    assert values["first_payment_to_payee"] is False
    assert values["payee_age_days"] == 10
    assert values["share_of_balance"] == 0.25
    assert values["receiver_age_days"] == 6
    assert values["sender_age_days"] is None
    assert values["receiver_senders_24h"] == 2
    assert values["receiver_new_payers_24h"] == 1
    assert values["receiver_passed_on_7d"] == 1
    assert values["receiver_hold_minutes"] == 90
    assert values["receiver_round_share"] == 0.75
    assert values["receiver_idle_days"] == pytest.approx(1 / 24)


def test_usual_amount_and_hour_need_enough_history():
    day = [(NOW - d * DAY, "me", "shop", 200) for d in (3, 2, 1)]
    assert features(*day[1:])["amount_vs_usual"] is None
    assert features(*day)["amount_vs_usual"] == 5
    assert features(*day)["hours_from_usual"] == pytest.approx(0, abs=1e-6)
    late = replace(PAYMENT, at=NOW + 12 * HOUR)
    assert features(*day, payment=late)["hours_from_usual"] == pytest.approx(12, abs=1e-6)


def test_without_history_only_the_request_is_used():
    values = compute(PAYMENT, None)
    assert values["share_of_balance"] == 0.25
    assert values["first_payment_to_payee"] is None
    assert values.keys() == features().keys()


people = st.sampled_from(["me", "you", "a", "b"])
transfers = st.lists(
    st.tuples(
        st.integers(NOW - 40 * DAY, NOW + DAY), people, people, st.integers(1, 10_000)
    ).filter(lambda t: t[1] != t[2]),
    max_size=30,
)


@given(transfers)
def test_windows_match_a_plain_count(items):
    values = features(*sorted(items))
    for name, length in (("5m", 5 * MINUTE), ("1h", HOUR), ("24h", DAY), ("7d", 7 * DAY)):
        sent = [a for at, s, _, a in items if s == "me" and NOW - length <= at < NOW]
        received = [a for at, _, r, a in items if r == "you" and NOW - length <= at < NOW]
        assert (values[f"sent_count_{name}"], values[f"sent_sum_{name}"]) == (len(sent), sum(sent))
        assert values[f"received_sum_{name}"] == sum(received)


@given(transfers)
def test_the_future_changes_nothing(items):
    items.sort()
    assert features(*items) == features(*(t for t in items if t[0] < NOW))


def test_history_is_limited_by_age_and_count():
    many = past(*((NOW - i * MINUTE, "me", "shop", i) for i in range(300, 0, -1))).before(PAYMENT)
    assert [e.amount for e in recent(many.sender, NOW)] == list(range(HISTORY_LIMIT, 0, -1))
    old = past(
        (NOW - HISTORY_DAYS * DAY - 1, "me", "shop", 1), (NOW - HISTORY_DAYS * DAY, "me", "shop", 2)
    )
    assert [e.amount for e in recent(old.before(PAYMENT).sender, NOW)] == [2]


@pytest.fixture(scope="module")
def replayed():
    """App payments of a small world, moved to end a day ago, with their offline features."""
    world = World(seed=5, people=60, days=25)
    start_normal_life(world)
    start_attacks(world, intensity=30)
    paid = [p for p in world.engine.run() if p.pay.channel == "app"]
    shift = history.time.time() - paid[-1].at - 86_400
    payments = [
        Payment(
            at=int((p.at + shift) * 1_000),
            sender=short(p.pay.sender.id),
            receiver=short(p.pay.receiver.id),
            amount_minor=p.pay.amount_minor,
            currency=p.pay.sender.currency,
            sender_balance_minor=p.balance_before,
            sender_opened_at=None,
            receiver_opened_at=None,
            session=SESSION_FEATURES,
        )
        for p in paid
    ]
    payments.sort(key=lambda p: p.at)
    named = [(f"{i:06d}", p) for i, p in enumerate(payments)]
    assert len(named) > 500
    return named, list(play(named))


def transfer(name: str, p: Payment) -> Transfer:
    return Transfer(name, p.at, p.sender, p.receiver, p.amount_minor)


def live(reader: Reader, p: Payment) -> dict:
    found, _ = reader.read(p.sender, p.receiver, p.at, "test")
    assert found is not None
    return compute(p, found)


@pytest.fixture
def reader(store, monkeypatch):
    # The time limit protects payments. Here it would only make a busy test machine fail.
    monkeypatch.setattr(history, "TIMEOUT_SECONDS", 5)
    return Reader()


def test_parity_when_events_arrive_in_order(replayed, store, reader):
    named, offline = replayed
    for (name, p), expected in zip(named, offline, strict=True):
        assert live(reader, p) == expected
        history.write(store, [transfer(name, p)])


def test_parity_when_events_arrive_late_twice_and_in_any_order(replayed, store, reader):
    named, offline = replayed
    arrivals = [transfer(*item) for item in named * 2]
    random.Random(1).shuffle(arrivals)  # noqa: S311
    for i in range(0, len(arrivals), 100):
        history.write(store, arrivals[i : i + 100])
    for (_, p), expected in zip(named, offline, strict=True):
        assert live(reader, p) == expected


def test_an_emptied_store_is_not_mistaken_for_no_history(store, reader):
    store.flushall()
    assert reader.read("me", "you", NOW, "test") == (None, 1)
    with pytest.raises(history.NotReadyError):
        history.write(store, [Transfer("1", NOW, "me", "you", 1)])


def test_history_without_payments_is_empty_not_missing(store, reader):
    assert reader.read("me", "you", NOW, "test")[0] == History([], [], None)
