"""Rule score for one payment."""

from app.models import Action, Reason

# shortcut: fixed rules in code, replaced in Phase 3 by versioned rules stored as data.
RULE_VERSION = "phase1-1"
LARGE_AMOUNT_MINOR = 500_000
WEIGHTS = {
    Reason.REMOTE_ACCESS: 40,
    Reason.ACTIVE_CALL: 25,
    Reason.FIRST_PAYMENT_TO_PAYEE: 20,
    Reason.LARGE_AMOUNT: 20,
}
WARN_FROM = 40
HOLD_FROM = 70


def score(features: dict) -> tuple[int, Action, list[Reason]]:
    hits = {
        Reason.REMOTE_ACCESS: features["remote_access"],
        Reason.ACTIVE_CALL: features["active_call"],
        Reason.FIRST_PAYMENT_TO_PAYEE: features["first_payment_to_payee"],
        Reason.LARGE_AMOUNT: features["amount_minor"] >= LARGE_AMOUNT_MINOR,
    }
    reasons = [reason for reason in WEIGHTS if hits[reason]]
    total = min(100, sum(WEIGHTS[reason] for reason in reasons))
    if total >= HOLD_FROM:
        return total, Action.HOLD, reasons
    if total >= WARN_FROM:
        return total, Action.WARN, reasons
    return total, Action.ALLOW, reasons
