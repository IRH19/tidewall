import pytest

from app.models import Action, Reason
from app.rules import LARGE_AMOUNT_MINOR, score

QUIET = {
    "amount_minor": 1_000,
    "first_payment_to_payee": False,
    "active_call": False,
    "remote_access": False,
}


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, (0, Action.ALLOW)),
        ({"first_payment_to_payee": True}, (20, Action.ALLOW)),
        ({"amount_minor": LARGE_AMOUNT_MINOR - 1, "first_payment_to_payee": True}, (20, "ALLOW")),
        ({"amount_minor": LARGE_AMOUNT_MINOR, "first_payment_to_payee": True}, (40, "WARN")),
        ({"active_call": True, "remote_access": True}, (65, Action.WARN)),
        (dict.fromkeys(QUIET, True) | {"amount_minor": LARGE_AMOUNT_MINOR}, (100, Action.HOLD)),
    ],
)
def test_score(changes, expected):
    assert score(QUIET | changes)[:2] == expected


def test_reasons_are_strongest_first():
    _, _, reasons = score(QUIET | {"active_call": True, "remote_access": True})
    assert reasons == [Reason.REMOTE_ACCESS, Reason.ACTIVE_CALL]
