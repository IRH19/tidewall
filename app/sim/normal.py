"""Honest behaviour, including the hard cases that look like scams or mule accounts."""

import math
from random import Random

from app.sim.engine import DAY, HOUR, MINUTE, Account, Pay, Story, Truth
from app.sim.world import FESTIVALS, Person, World, money, tidy

# Honest behaviour that a naive detector gets wrong.
HARD_NEGATIVES = (
    "house_deposit",
    "trip_fund",
    "shared_rent",
    "online_seller",
    "payroll",
    "night_emergency",
    "study_money_from_abroad",
    "remittance_home",
    "daily_takings",
    "account_wakes_up",
)


def truth(scenario: str) -> Truth:
    return Truth("normal", scenario)


def festive(day: int) -> bool:
    return any(peak - before <= day <= peak + 2 for peak, before in FESTIVALS)


def poisson(rng: Random, mean: float) -> int:
    limit, product, n = math.exp(-mean), rng.random(), 0
    while product > limit:
        product *= rng.random()
        n += 1
    return n


def spending(world: World, p: Person) -> Story:
    rng = p.rng
    for day in range(world.day_of(p.active_from), world.days):
        mean = p.spend_rate * (1.7 if festive(day) else 1.0) * (1.25 if day % 7 in (2, 3) else 1.0)
        times = sorted(world.day_time(rng, day, p.hour_shift) for _ in range(poisson(rng, mean)))
        for at in times:
            yield at
            usual = rng.random() < 0.7
            shop = rng.choice(p.shops if usual else world.shops[p.account.currency])
            yield Pay(p.account, shop, money(rng, p.account, 24, 0.95), truth("shopping"), "qr")


def income(world: World, p: Person) -> Story:
    """Salary or pension, then rent and bills in the days after it."""
    rng = p.rng
    currency = p.account.currency
    landlord = world.open_account("person", currency)
    billers = rng.sample(world.billers[currency], 3)
    source = rng.choice(world.employers[currency])
    from_abroad = p.account.group == "student"
    if from_abroad:
        source = rng.choice(world.abroad[currency])
    pay_day = rng.choice([25, 27, 28, 30])
    rent = tidy(rng, int(p.income * rng.uniform(0.18, 0.38)), 0.9)
    first = world.day_of(p.active_from)
    for day in range(pay_day, world.days, 30):
        if day < first:
            continue
        if from_abroad:
            yield world.day_time(rng, day)
            amount = tidy(rng, int(p.income * rng.uniform(0.8, 2.2)))
            yield Pay(source, p.account, amount, truth("study_money_from_abroad"), "batch")
        else:
            yield world.start + day * DAY + int(rng.uniform(6, 11) * HOUR)
            amount = int(p.income * rng.uniform(0.97, 1.06))
            yield Pay(source, p.account, amount, truth("payroll"), "batch")
        yield world.later(rng, 20)
        if p.index % 4:  # the others own their home
            scheduled = p.index % 3 == 0
            session = world.session(rng, p.account, new_payee=False)
            channel = "scheduled" if scheduled else "app"
            yield Pay(p.account, landlord, rent, truth("rent"), channel, session)
        if p.account.group == "foreign_worker":
            yield world.later(rng, 12)
            home = world.abroad[currency][p.index % len(world.abroad[currency])]
            amount = tidy(rng, int(p.account.balance * rng.uniform(0.25, 0.75)))
            session = world.session(rng, p.account, new_payee=False)
            yield Pay(p.account, home, amount, truth("remittance_home"), "app", session)
        for biller in billers:
            yield world.later(rng, 14)
            amount = money(rng, p.account, 110, 0.6)
            yield Pay(p.account, biller, amount, truth("bills"), "scheduled")


def social(world: World, p: Person) -> Story:
    """Family, friends and one-off payees."""
    rng = world.rng(f"social/{p.index}")
    at = p.active_from
    rate_days = rng.lognormvariate(math.log(5), 0.5)
    gifts = [peak for peak, _ in FESTIVALS if rng.random() < 0.4]
    while True:
        at += int(rng.expovariate(1 / (rate_days * DAY)))
        day = world.day_of(at)
        yield world.day_time(rng, day, p.hour_shift)
        while gifts and day > gifts[0] + 6:
            gifts.pop(0)  # too late for this one
        if gifts and day >= gifts[0]:
            gifts.pop(0)
            for relative in rng.sample(p.payees, min(len(p.payees), 6)):
                yield world.engine.now + int(rng.uniform(1, 6) * MINUTE)
                amount = tidy(rng, money(rng, p.account, 50, 0.5), 0.9)
                session = world.session(rng, p.account, new_payee=False)
                yield Pay(p.account, relative, amount, truth("festive_gifts"), "app", session)
        new = rng.random() < 0.3
        receiver = rng.choice(p.payees)
        scenario = "family_and_friends"
        median, spread = 85, 1.0
        if new:
            kind = rng.random()
            currency = p.account.currency
            if kind < 0.55:
                receiver = rng.choice(world.by_currency[currency]).account
            elif kind < 0.8:
                receiver, scenario = rng.choice(world.firms[currency]), "service_fee"
                median, spread = 420, 1.2
            else:
                receiver, scenario = rng.choice(world.cash_out[currency]), "crypto_or_gift_card"
                median, spread = 260, 1.2
            if receiver is p.account:
                continue
            if rng.random() < 0.35:
                p.payees.append(receiver)
        amount = tidy(rng, money(rng, p.account, median, spread))
        yield Pay(
            p.account, receiver, amount, truth(scenario), "app", world.session(rng, p.account, new)
        )


def new_phones(world: World, p: Person) -> Story:
    rng = world.rng(f"phone/{p.index}")
    at = world.start
    while True:
        at += int(rng.expovariate(1 / (400 * DAY)))
        yield at
        p.account.device = f"device-{rng.randrange(16**10):010x}"
        p.account.device_since = at


def travel(world: World, p: Person) -> Story:
    """A trip moves the hours at which someone pays."""
    rng = world.rng(f"travel/{p.index}")
    yield world.start + int(rng.uniform(0, world.days) * DAY)
    usual, p.hour_shift = p.hour_shift, p.hour_shift + rng.uniform(-9, 9)
    yield world.engine.now + int(rng.uniform(4, 16) * DAY)
    p.hour_shift = usual


def house_deposit(world: World, p: Person) -> Story:
    """Savings come in, and most of the balance goes to a payee never paid before."""
    rng = world.rng(f"house/{p.index}")
    currency = p.account.currency
    yield p.active_from + int(rng.uniform(0.02, 0.98) * (world.end - p.active_from))
    amount = tidy(rng, money(rng, p.account, 16_000, 0.7), 0.7)
    fund = rng.choice(world.firms[currency])
    yield Pay(fund, p.account, amount, truth("own_savings"), "batch")
    yield world.later(rng, 9)
    session = world.session(
        rng, p.account, True, active_call=0.35, limit_raised=0.55, pasted_account=0.6, slower=2
    )
    receiver = rng.choice(world.firms[currency])
    yield Pay(p.account, receiver, amount, truth("house_deposit"), "app", session)


def trip_fund(world: World, p: Person) -> Story:
    """Friends pay one person, who then pays an agency: money in from many, out to one."""
    rng = world.rng(f"trip/{p.index}")
    yield p.active_from + int(rng.uniform(0.02, 0.95) * (world.end - p.active_from))
    others = world.by_currency[p.account.currency]
    share = tidy(rng, money(rng, p.account, 380, 0.6), 0.9)
    paid = 0
    for friend in rng.sample(others, min(len(others), rng.randint(5, 14))):
        yield world.later(rng, 3)
        if friend is p:
            continue
        session = world.session(rng, friend.account, new_payee=rng.random() < 0.5)
        paid += yield Pay(friend.account, p.account, share, truth("trip_fund"), "app", session)
    yield world.later(rng, 8)
    session = world.session(rng, p.account, new_payee=True)
    agency = rng.choice(world.firms[p.account.currency])
    yield Pay(p.account, agency, int(share * paid * 0.97), truth("trip_fund"), "app", session)


def shared_rent(world: World, p: Person) -> Story:
    """One flatmate collects everyone's rent each month and passes nearly all of it on."""
    rng = world.rng(f"flat/{p.index}")
    others = [m.account for m in world.by_currency[p.account.currency] if m is not p]
    flatmates = rng.sample(others, rng.randint(2, 5))
    landlord = world.open_account("person", p.account.currency)
    share = tidy(rng, money(rng, p.account, 550, 0.4), 0.9)
    first = world.day_of(p.active_from) + rng.randrange(30)
    for day in range(first, world.days, 30):
        paid = 1
        for flatmate in flatmates:
            yield world.day_time(rng, day)
            yield world.later(rng, 5)
            session = world.session(rng, flatmate, new_payee=day == first)
            paid += yield Pay(flatmate, p.account, share, truth("shared_rent"), "app", session)
        yield world.later(rng, 6)
        session = world.session(rng, p.account, new_payee=day == first)
        yield Pay(p.account, landlord, share * paid, truth("shared_rent"), "app", session)


def online_seller(world: World, p: Person) -> Story:
    """Many strangers pay a little, and the seller soon pays suppliers."""
    rng = world.rng(f"seller/{p.index}")
    buyers = world.by_currency[p.account.currency]
    supplier = rng.choice(world.firms[p.account.currency])
    price = rng.lognormvariate(math.log(65), 0.7)
    for day in range(world.day_of(p.active_from), world.days):
        orders = poisson(rng, p.spend_rate * 1.6)
        for at in sorted(world.day_time(rng, day) for _ in range(orders)):
            yield at
            buyer = rng.choice(buyers).account
            if buyer is p.account:
                continue
            amount = money(rng, buyer, price, 0.5)
            session = world.session(rng, buyer, new_payee=True, name_mismatch=0.15)
            yield Pay(buyer, p.account, amount, truth("online_seller"), "app", session)
        if day % 3 == p.index % 3:
            yield world.later(rng, 2)
            amount = int(p.account.balance * rng.uniform(0.4, 0.9))
            session = world.session(rng, p.account, new_payee=False)
            yield Pay(p.account, supplier, amount, truth("daily_takings"), "app", session)


def night_emergency(world: World, p: Person) -> Story:
    """A worried relative calls at night and money is sent at once, sometimes to someone new."""
    rng = world.rng(f"emergency/{p.index}")
    day = rng.randrange(world.day_of(p.active_from), world.days)
    yield world.start + day * DAY + int(rng.uniform(0.5, 5) * HOUR)
    new = rng.random() < 0.6
    receiver = rng.choice(world.by_currency[p.account.currency]).account
    receiver = receiver if new and receiver is not p.account else rng.choice(p.payees)
    amount = tidy(rng, int(p.account.balance * rng.uniform(0.2, 0.9)), 0.8)
    session = world.session(
        rng, p.account, new, active_call=0.65, limit_raised=0.15, pasted_account=0.4
    )
    yield Pay(p.account, receiver, amount, truth("night_emergency"), "app", session)


def account_wakes_up(world: World, account: Account) -> Story:
    """An old account comes back into use for an honest reason."""
    rng = world.rng(f"wake/{account.id}")
    yield world.start + int(rng.uniform(0.05, 0.95) * world.days) * DAY + 10 * HOUR
    amount = money(rng, account, 2_600, 0.7)
    employer = rng.choice(world.employers[account.currency])
    yield Pay(employer, account, amount, truth("account_wakes_up"), "batch")
    for _ in range(rng.randint(2, 9)):
        yield world.later(rng, 30)
        receiver = rng.choice(world.by_currency[account.currency]).account
        part = tidy(rng, int(account.balance * rng.uniform(0.1, 0.7)))
        session = world.session(rng, account, new_payee=True)
        yield Pay(account, receiver, part, truth("account_wakes_up"), "app", session)


def small_business(world: World, p: Person) -> Story:
    """Monthly supplier invoices, some large. These owners are the targets of invoice scams."""
    rng = world.rng(f"business/{p.index}")
    suppliers = rng.sample(world.firms[p.account.currency], 4)
    customers = world.employers[p.account.currency]
    day = world.day_of(p.active_from) + rng.randint(0, 9)
    while day < world.days:
        yield world.day_time(rng, day)
        amount = money(rng, p.account, 7_500, 0.7)
        yield Pay(rng.choice(customers), p.account, amount, truth("invoice_received"), "batch")
        for supplier in rng.sample(suppliers, rng.randint(1, 3)):
            yield world.later(rng, 26)
            new = rng.random() < 0.1
            receiver = rng.choice(world.firms[p.account.currency]) if new else supplier
            session = world.session(rng, p.account, new, pasted_account=0.5)
            bill = int(amount * rng.uniform(0.1, 0.42))
            yield Pay(p.account, receiver, bill, truth("supplier_invoice"), "app", session)
        day += rng.randint(8, 24)


def start_normal_life(world: World) -> None:
    rng = world.rng("who")
    spawn = world.engine.spawn
    for p in world.people:
        at = p.active_from
        for story in (spending, income, social, new_phones):
            spawn(at, story(world, p))
        self_employed = p.account.group == "self_employed"
        if self_employed:
            spawn(at, small_business(world, p))
        # shortcut: life events are drawn once per person, enough until a study needs whole years.
        for chance, story in (
            (0.25, travel),
            (0.05, house_deposit),
            (0.12, trip_fund),
            (0.05, shared_rent),
            (0.30 if self_employed else 0.04, online_seller),
            (0.08, night_emergency),
        ):
            if rng.random() < chance:
                spawn(at, story(world, p))
    for account in world.dormant[::2]:  # the other half is left for mule recruiters, or for nobody
        spawn(world.start, account_wakes_up(world, account))
