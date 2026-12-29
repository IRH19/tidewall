"""The fictional population: banks, people, businesses, shops and employers."""

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime
from random import Random

from app.sim.engine import DAY, HOUR, MINUTE, UTC_OFFSET, Account, Engine, Session

START = int(datetime(2026, 1, 1, tzinfo=UTC).timestamp()) - UTC_OFFSET
BANKS = {
    "MYR": ["Fictional Bank Merbok", "Fictional Bank Kelisa", "Fictional Bank Lantern"],
    "SGD": ["Fictional Bank Strait", "Fictional Bank Orchid"],
}
# Amounts are written in ringgit and scaled for Singapore dollars.
SCALE = {"MYR": 1.0, "SGD": 0.4}
GROUPS = {
    "salaried": 0.52,
    "student": 0.12,
    "foreign_worker": 0.12,
    "retiree": 0.10,
    "self_employed": 0.14,
}
# Local dates of Chinese New Year and Hari Raya Aidilfitri in 2026, with the busy days before them.
FESTIVALS = [(47, 14), (79, 20)]
TRAIN_SHARE, VALIDATION_SHARE = 0.6, 0.2


@dataclass(slots=True)
class Person:
    index: int
    account: Account
    rng: Random
    income: int
    spend_rate: float
    hour_shift: float
    shops: list[Account]
    payees: list[Account] = field(default_factory=list)
    active_from: int = 0


class World:
    def __init__(self, seed: int = 1, people: int = 8_000, days: int = 180):
        self.seed, self.days = seed, days
        self.start, self.end = START, START + days * DAY
        self.test_start = START + round(days * (TRAIN_SHARE + VALIDATION_SHARE)) * DAY
        self.engine = Engine(self.start, self.end)
        self.accounts: list[Account] = []
        self._used: set[str] = set()
        rng = self._rng = self.rng("world")

        def many(kind: str, per_person: float) -> dict[str, list[Account]]:
            return {
                currency: [
                    self.open_account(kind, currency)
                    for _ in range(max(6, round(people * per_person * share)))
                ]
                for currency, share in (("MYR", 0.75), ("SGD", 0.25))
            }

        self.shops = many("shop", 0.06)
        self.billers = many("biller", 0.004)
        self.employers = many("employer", 0.02)
        self.firms = many("firm", 0.02)  # lawyers, colleges, agencies and suppliers
        self.abroad = many("abroad", 0.006)
        # Crypto, gift card and remittance shops. Honest customers use them too.
        self.cash_out = many("cash_out", 0.004)
        self.people = [self._person(i) for i in range(people)]
        self.dormant = [self.open_account("person", self._currency()) for _ in range(people // 25)]
        by_currency = {c: [p for p in self.people if p.account.currency == c] for c in BANKS}
        for person in self.people:
            others = by_currency[person.account.currency]
            person.payees = [p.account for p in rng.sample(others, min(6, len(others)))]
        self.by_currency = by_currency

    def rng(self, name: str) -> Random:
        """Every story has its own numbers, so adding one does not change the others."""
        return Random(f"{self.seed}/{name}")  # noqa: S311

    def _currency(self) -> str:
        return "MYR" if self._rng.random() < 0.75 else "SGD"

    def open_account(
        self, kind: str, currency: str, group: str = "", opened_at: int | None = None
    ) -> Account:
        rng = self._rng
        while (number := f"FAKE-{rng.randrange(10**10):010d}") in self._used:
            pass
        self._used.add(number)
        business = kind != "person"
        if opened_at is None:
            opened_at = self.start - int(rng.uniform(20, 3_650) * DAY)
        account = Account(
            id=number,
            bank=rng.choice(BANKS[currency]),
            currency=currency,
            kind=kind,
            group=group or kind,
            opened_at=opened_at,
            # Large organisations are never short of money in this world.
            balance=10**13 if business else 0,
            device=f"device-{rng.randrange(16**10):010x}",
        )
        if not business:
            account.balance = money(rng, account, 2_500, 1.1)
        self.accounts.append(account)
        return account

    def _person(self, index: int) -> Person:
        rng = self.rng(f"person/{index}")
        group = rng.choices(list(GROUPS), list(GROUPS.values()))[0]
        opened_at = None
        if rng.random() < 0.08:  # an honest customer who opens an account during the period
            opened_at = self.start + int(rng.uniform(0, self.days * 0.95) * DAY)
        account = self.open_account("person", self._currency(), group, opened_at)
        if self.accounts and rng.random() < 0.04:  # families share a phone or tablet
            account.device = rng.choice(
                [a for a in self.accounts[-40:] if a.kind == "person"]
            ).device
        median = {"salaried": 4_200, "student": 1_300, "foreign_worker": 2_100, "retiree": 2_000}
        return Person(
            index=index,
            account=account,
            rng=rng,
            income=money(rng, account, median.get(group, 3_500), 0.45),
            spend_rate=min(4.0, rng.lognormvariate(0, 0.5)) * 1.1,
            hour_shift=rng.choice([8, -7]) if rng.random() < 0.07 else rng.gauss(0, 1),
            shops=rng.sample(self.shops[account.currency], 6),
            active_from=max(self.start, account.opened_at),
        )

    def day_time(self, rng: Random, day: int, shift: float = 0.0) -> int:
        """A time on a local day. Most people pay around lunch and in the evening."""
        if rng.random() < 0.03:
            hour = rng.uniform(0, 24)
        else:
            hour = rng.gauss(12.8, 2.2) if rng.random() < 0.45 else rng.gauss(19.6, 2.1)
        return self.start + day * DAY + int(((hour + shift) % 24) * HOUR)

    def later(self, rng: Random, median_hours: float) -> int:
        """A moment after now at which someone acts by hand. Few people do that at night."""
        at = self.engine.now + wait(rng, median_hours)
        if median_hours >= 12:  # long enough to fall into the daily rhythm again
            usual = self.day_time(rng, self.day_of(at))
            return usual if usual > self.engine.now else at
        hour = (at + UTC_OFFSET) % DAY / HOUR
        if hour < 7 and rng.random() < 0.85:
            at += int((7 - hour + rng.uniform(0, 5)) * HOUR)
        return at

    def day_of(self, at: int) -> int:
        return (at - self.start) // DAY

    def session(self, rng: Random, account: Account, new_payee: bool, **chance: float) -> Session:
        """Honest customers also talk on the phone, share screens and paste account numbers."""

        def hit(name: str, usual: float) -> bool:
            return rng.random() < chance.get(name, usual)

        return Session(
            active_call=hit("active_call", 0.07 if new_payee else 0.03),
            remote_access=hit("remote_access", 0.006),
            new_device=self.engine.now - account.device_since < 3 * DAY,
            pasted_account=hit("pasted_account", 0.45 if new_payee else 0.04),
            limit_raised=hit("limit_raised", 0.02),
            name_mismatch=new_payee and hit("name_mismatch", 0.06),
            seconds_on_screen=int(
                min(1_800, rng.lognormvariate(math.log(55 if new_payee else 22), 0.7))
                * chance.get("slower", 1)
            ),
        )


def money(rng: Random, account: Account, median: float, spread: float) -> int:
    """An amount in minor units around a median given in ringgit."""
    return max(
        100, int(rng.lognormvariate(math.log(median * SCALE[account.currency]), spread) * 100)
    )


def tidy(rng: Random, amount: int, chance: float = 0.6) -> int:
    """People often send round amounts, whatever the reason."""
    if rng.random() > chance:
        return amount
    step = 1_000 if amount < 50_000 else 10_000 if amount < 500_000 else 50_000
    return max(step, round(amount / step) * step)


def wait(rng: Random, median_hours: float, spread: float = 0.8) -> int:
    return max(MINUTE, int(rng.lognormvariate(math.log(median_hours), spread) * HOUR))
