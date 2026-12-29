from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt


class Action(StrEnum):
    ALLOW = "ALLOW"
    WARN = "WARN"
    HOLD = "HOLD"


class Reason(StrEnum):
    FIRST_PAYMENT_TO_PAYEE = "FIRST_PAYMENT_TO_PAYEE"
    LARGE_AMOUNT = "LARGE_AMOUNT"
    ACTIVE_CALL = "ACTIVE_CALL"
    REMOTE_ACCESS = "REMOTE_ACCESS"


AccountNumber = Annotated[str, Field(pattern=r"^[A-Z0-9-]{6,34}$")]


class Session(BaseModel):
    """Signals from the customer's device. Simulated in this project."""

    model_config = ConfigDict(extra="forbid")
    active_call: StrictBool
    remote_access: StrictBool


class PaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sender_account: AccountNumber
    receiver_account: AccountNumber
    amount_minor: Annotated[StrictInt, Field(gt=0, le=10**12, description="In sen or cents")]
    currency: Literal["MYR", "SGD"]
    session: Session


class Decision(BaseModel):
    decision_id: UUID
    action: Action
    reasons: list[Reason]


class Alert(BaseModel):
    seq: int
    id: UUID
    decision_id: UUID
    opened_at: datetime
    action: Action
    reasons: list[Reason]
    amount_minor: int
    currency: str
    sender_last4: str
    receiver_last4: str


class AlertPage(BaseModel):
    items: list[Alert]
    next_cursor: int | None = Field(description="Pass as `before` to get the next, older page")


class Problem(BaseModel):
    """An error in the RFC 9457 format."""

    type: str = "about:blank"
    title: str
    status: int
    detail: str | None = None


PAYMENTS_SCORED = "payments.scored"


class PaymentScored(BaseModel):
    """Event on the payments.scored topic."""

    version: Literal[1] = 1
    event_id: UUID
    decision_id: UUID
    action: Action
