"""Runs many small stories at once, in time order.

A story is a generator. It yields a time to wake up again, or a payment to make now, and gets back
whether the payment went through.
"""

from collections.abc import Generator, Iterator
from dataclasses import dataclass, field
from heapq import heappop, heappush
from itertools import count

MINUTE, HOUR, DAY = 60, 3_600, 86_400
UTC_OFFSET = 8 * HOUR  # Malaysia and Singapore share one time zone without daylight saving


@dataclass(slots=True, eq=False)
class Account:
    id: str
    bank: str
    currency: str
    kind: str
    group: str
    opened_at: int
    balance: int
    device: str
    device_since: int = 0


@dataclass(slots=True, frozen=True)
class Session:
    """What the bank's app could see on the customer's phone. Simulated."""

    active_call: bool = False
    remote_access: bool = False
    new_device: bool = False
    pasted_account: bool = False
    limit_raised: bool = False
    name_mismatch: bool = False
    seconds_on_screen: int = 0


@dataclass(slots=True, frozen=True)
class Truth:
    """What really happened. Never part of the data a model may see."""

    kind: str  # normal, scam or mule
    scenario: str
    episode: str = ""


@dataclass(slots=True, frozen=True)
class Pay:
    sender: Account
    receiver: Account
    amount_minor: int
    truth: Truth
    channel: str = "app"
    session: Session = Session()


@dataclass(slots=True, frozen=True)
class Payment:
    id: int
    at: int
    pay: Pay
    device: str
    balance_before: int


Story = Generator[int | Pay, bool | None]


@dataclass
class Engine:
    now: int
    end: int
    _queue: list = field(default_factory=list)
    _order: count = field(default_factory=count)
    _ids: count = field(default_factory=lambda: count(1))

    def spawn(self, at: int, story: Story) -> None:
        heappush(self._queue, (at, next(self._order), story))

    def run(self) -> Iterator[Payment]:
        while self._queue and self._queue[0][0] < self.end:
            self.now, _, story = heappop(self._queue)
            result = None
            while True:
                try:
                    step = story.send(result)
                except StopIteration:
                    break
                if isinstance(step, int):
                    self.spawn(max(step, self.now), story)
                    break
                payment = self._settle(step)
                result = payment is not None
                if payment:
                    yield payment

    def _settle(self, pay: Pay) -> Payment | None:
        """Refuses what a bank would refuse, so no story has to check it."""
        if (
            pay.sender is pay.receiver
            or max(pay.sender.opened_at, pay.receiver.opened_at) > self.now
            or not 0 < pay.amount_minor <= pay.sender.balance
        ):
            return None
        payment = Payment(next(self._ids), self.now, pay, pay.sender.device, pay.sender.balance)
        pay.sender.balance -= pay.amount_minor
        pay.receiver.balance += pay.amount_minor
        return payment
