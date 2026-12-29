from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    model_validator,
)

from app.features import HISTORY_DAYS


class Action(StrEnum):
    ALLOW = "ALLOW"
    WARN = "WARN"
    HOLD = "HOLD"
    BLOCK = "BLOCK"


class Reason(StrEnum):
    FIRST_PAYMENT_TO_PAYEE = "FIRST_PAYMENT_TO_PAYEE"
    LARGE_AMOUNT = "LARGE_AMOUNT"
    ACTIVE_CALL = "ACTIVE_CALL"
    REMOTE_ACCESS = "REMOTE_ACCESS"
    MOST_OF_BALANCE = "MOST_OF_BALANCE"
    UNUSUAL_AMOUNT = "UNUSUAL_AMOUNT"
    NAME_MISMATCH = "NAME_MISMATCH"
    LIMIT_RAISED = "LIMIT_RAISED"
    PASTED_ACCOUNT = "PASTED_ACCOUNT"
    NEW_ACCOUNT = "NEW_ACCOUNT"
    MONEY_MOVES_ON = "MONEY_MOVES_ON"
    NEW_DEVICE = "NEW_DEVICE"
    LONG_ON_SCREEN = "LONG_ON_SCREEN"
    UNUSUAL_HOUR = "UNUSUAL_HOUR"
    MANY_PAYMENTS = "MANY_PAYMENTS"
    COMBINED_SIGNS = "COMBINED_SIGNS"
    RISKY_RECEIVER = "RISKY_RECEIVER"
    CONFIRMED_MULE = "CONFIRMED_MULE"


CLOCK_SKEW = timedelta(minutes=5)
AccountNumber = Annotated[str, Field(pattern=r"^[A-Z0-9-]{6,34}$")]


class Session(BaseModel):
    """Signals from the customer's device. Simulated in this project."""

    model_config = ConfigDict(extra="forbid")
    active_call: StrictBool
    remote_access: StrictBool
    new_device: StrictBool
    pasted_account: StrictBool
    limit_raised: Annotated[StrictBool, Field(description="In the days before the payment")]
    name_mismatch: Annotated[StrictBool, Field(description="The typed name is not the holder's")]
    seconds_on_screen: Annotated[StrictInt, Field(ge=0, le=86_400)]


class PaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sender_account: AccountNumber
    receiver_account: AccountNumber
    amount_minor: Annotated[StrictInt, Field(gt=0, le=10**12, description="In sen or cents")]
    currency: Literal["MYR", "SGD"]
    initiated_at: Annotated[
        AwareDatetime,
        Field(description=f"When the customer sent it. At most {HISTORY_DAYS} days ago"),
    ]
    sender_balance_minor: Annotated[StrictInt, Field(ge=0, le=10**15)]
    sender_opened_at: AwareDatetime | None = None
    receiver_opened_at: Annotated[
        AwareDatetime | None, Field(description="Leave out when the bank does not know it")
    ] = None
    session: Session

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.sender_account == self.receiver_account:
            raise ValueError("sender and receiver are the same account")
        now = datetime.now(UTC)
        if not now - timedelta(days=HISTORY_DAYS) <= self.initiated_at <= now + CLOCK_SKEW:
            raise ValueError(f"initiated_at must be within the last {HISTORY_DAYS} days")
        return self


class Decision(BaseModel):
    decision_id: UUID
    action: Action
    reasons: list[Reason]
    degraded: Annotated[
        bool,
        Field(description="Decided by the rules only: history or model was unavailable"),
    ]


class Alert(BaseModel):
    seq: int
    id: UUID
    decision_id: UUID
    opened_at: datetime
    action: Action
    reasons: list[Reason]
    degraded: bool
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

    # Compatible changes get a new version in the registry. Only a breaking one changes this.
    version: Literal[1] = 1
    event_id: UUID
    decision_id: UUID
    action: Action
