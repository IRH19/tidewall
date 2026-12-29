"""Scams, and the mule rings that move the money on."""

import math
from dataclasses import dataclass
from random import Random

from app.sim.engine import DAY, HOUR, Account, Pay, Story, Truth
from app.sim.world import GROUPS, World, money, tidy, wait


@dataclass(frozen=True)
class Scam:
    payments: tuple[int, int]
    gap_hours: float  # median time between payments of one victim
    amount: float  # median of the first payment in ringgit
    growth: float = 1.0  # victims who trust the scam pay more each time
    share_of_balance: tuple[float, float] | None = None
    active_call: float = 0.08
    remote_access: float = 0.01
    limit_raised: float = 0.05
    pasted_account: float = 0.55
    name_mismatch: float = 0.2
    slower: float = 1.4
    business: bool = False
    weight: float = 1.0
    # How victims report it
    reported: float = 0.75
    report_days: float = 4  # median


SCAMS = {
    "investment": Scam(
        (2, 6), 110, 1_300, 1.55, limit_raised=0.2, reported=0.7, report_days=32, weight=1.3
    ),
    "fake_official": Scam(
        (1, 3),
        0.7,
        5_200,
        share_of_balance=(0.35, 0.95),
        active_call=0.72,
        remote_access=0.22,
        limit_raised=0.3,
        slower=2.4,
        reported=0.85,
        report_days=1.5,
    ),
    "job": Scam((3, 7), 16, 140, 1.7, reported=0.7, report_days=8),
    "e_commerce": Scam(
        (1, 1), 1, 260, name_mismatch=0.3, slower=1.0, reported=0.6, report_days=7, weight=1.8
    ),
    "loan": Scam((1, 4), 20, 420, 1.15, active_call=0.25, reported=0.65, report_days=6, weight=2),
    "business_email": Scam(
        (1, 2),
        40,
        9_000,
        active_call=0.04,
        name_mismatch=0.45,
        business=True,
        slower=0.9,
        reported=0.9,
        report_days=12,
        weight=1.6,
    ),
}


@dataclass(frozen=True)
class Pattern:
    route: str  # split, direct, chain or cycle
    hold_hours: float  # median time before the money moves on
    size: tuple[int, int] = (4, 9)
    moved_on: tuple[float, float] = (0.86, 0.98)
    recruits: str = "customers"  # customers, dormant or new
    shared_device: bool = False


PATTERNS = {
    "fan_in_fan_out": Pattern("split", 5),
    "pass_through": Pattern("direct", 0.6, (2, 4)),
    "layered_chain": Pattern("chain", 2.5, (4, 7)),
    "cycle": Pattern("cycle", 3, (3, 6)),
    "dormant_wakes_up": Pattern("direct", 1.5, (2, 3), recruits="dormant"),
    "new_account_ring": Pattern("split", 3, (4, 8), recruits="new"),
    "shared_device_ring": Pattern("split", 2, (3, 6), shared_device=True),
    "mixed_use": Pattern("direct", 40, (2, 5), moved_on=(0.35, 0.8)),
}

SMALLEST_SCAM = 2_000  # minor units

# These appear only in the test period, so no model can learn them.
HELD_OUT_SCAMS = ("loan", "business_email")
HELD_OUT_PATTERNS = ("cycle", "shared_device_ring")


@dataclass(eq=False)
class Ring:
    id: str
    pattern: str
    currency: str
    members: list[Account]
    start: int
    end: int


def recruit(world: World, rng: Random, pattern: Pattern, currency: str, start: int) -> list:
    size = rng.randint(*pattern.size)
    if pattern.recruits == "new":
        return [
            world.open_account(
                "person", currency, rng.choice(list(GROUPS)), start - int(rng.uniform(1, 25) * DAY)
            )
            for _ in range(size)
        ]
    if pattern.recruits == "dormant":
        # Odd ones only: the even ones wake up for honest reasons.
        pool = [a for a in world.dormant[1::2] if a.currency == currency]
    else:
        # Recruited at random, so no customer group is a clue.
        pool = [p.account for p in world.by_currency[currency] if p.active_from < start]
    return rng.sample(pool, min(size, len(pool)))


def make_rings(world: World) -> list[Ring]:
    rng = world.rng("rings")
    rings = []
    for i in range(max(16, round(len(world.people) * world.days / 9_000))):
        start = world.start + int(rng.uniform(0.02, 0.97) * world.days * DAY)
        known = [p for p in PATTERNS if p not in HELD_OUT_PATTERNS]
        # The test period opens with every pattern, so even a small world has them all.
        # Held-out ones are twice as likely there, or there would be too few to judge.
        name = rng.choice([*PATTERNS, *HELD_OUT_PATTERNS] if start >= world.test_start else known)
        rings.append((start, name, f"ring-{i}"))
    for i, name in enumerate(PATTERNS):
        opens = world.test_start if name in HELD_OUT_PATTERNS else world.start + DAY
        rings.append((opens + int(rng.uniform(0, 3) * DAY), name, f"ring-first-{i}"))
    made = []
    for start, name, ring_id in rings:
        pattern = PATTERNS[name]
        currency = "MYR" if rng.random() < 0.75 else "SGD"
        members = recruit(world, rng, pattern, currency, start)
        if len(members) < 2:
            continue
        end = start + int(rng.uniform(6, 30) * DAY)
        made.append(Ring(ring_id, name, currency, members, start, end))
    return made


def move_on(world: World, rng: Random, ring: Ring, holder: Account, amount: int) -> Story:
    """What the ring does after a victim pays one of its accounts."""
    pattern = PATTERNS[ring.pattern]
    others = [m for m in ring.members if m is not holder]
    label = Truth("mule", ring.pattern, ring.id)

    def out_of_ring() -> Account:
        return rng.choice(world.cash_out[ring.currency] + world.abroad[ring.currency])

    def pay(sender: Account, receiver: Account, sent: int) -> Pay:
        session = world.session(rng, sender, new_payee=rng.random() < 0.5, pasted_account=0.3)
        return Pay(sender, receiver, sent, label, "app", session)

    def part(of: int) -> int:
        return tidy(rng, int(of * rng.uniform(*pattern.moved_on)), 0.3)

    yield world.engine.now + wait(rng, pattern.hold_hours)
    if pattern.route == "direct":
        yield pay(holder, out_of_ring() if rng.random() < 0.6 else rng.choice(others), part(amount))
    elif pattern.route == "split":
        total = part(amount)
        for member in rng.sample(others, rng.randint(min(2, len(others)), min(5, len(others)))):
            share = int(total * rng.uniform(0.15, 0.45))
            yield world.engine.now + wait(rng, 0.4)
            if (yield pay(holder, member, share)):
                world.engine.spawn(
                    world.engine.now + wait(rng, pattern.hold_hours),
                    iter_once(pay(member, out_of_ring(), part(share))),
                )
    else:
        route = rng.sample(others, len(others))
        route.append(holder if pattern.route == "cycle" else out_of_ring())
        for receiver in route:
            amount = part(amount)
            if not (yield pay(holder, receiver, amount)):
                return
            holder = receiver
            yield world.engine.now + wait(rng, pattern.hold_hours)


def iter_once(pay: Pay) -> Story:
    yield pay


def scam_story(world: World, rings: list[Ring], number: int) -> Story:
    rng = world.rng(f"scam/{number}")
    # Local daytime, because scammers work office hours too, with some late ones.
    hour = rng.gauss(14, 3.5) % 24 if rng.random() < 0.9 else rng.uniform(0, 24)
    yield world.start + int(rng.uniform(1, world.days)) * DAY + int(hour * HOUR)
    names = [n for n in SCAMS if n not in HELD_OUT_SCAMS or world.engine.now >= world.test_start]
    name = rng.choices(names, [SCAMS[n].weight for n in names])[0]
    scam = SCAMS[name]
    open_rings = [r for r in rings if r.start <= world.engine.now < r.end]
    if not open_rings:
        return
    ring = rng.choice(open_rings)
    victims = [
        p
        for p in world.by_currency[ring.currency]
        if p.active_from <= world.engine.now
        and p.account not in ring.members
        and (p.account.group == "self_employed" or not scam.business)
    ]
    if not victims:
        return
    victim = rng.choice(victims).account
    label = Truth("scam", name, f"{name}-{number}")
    collector = rng.choice(ring.members)
    amount = money(rng, victim, scam.amount, 0.75)
    for payment in range(rng.randint(*scam.payments)):
        if payment:
            yield world.later(rng, scam.gap_hours)
            amount = int(amount * scam.growth * rng.uniform(0.8, 1.2))
            if rng.random() < 0.35:
                collector = rng.choice(ring.members)
        if scam.share_of_balance:
            amount = int(victim.balance * rng.uniform(*scam.share_of_balance))
        sent = tidy(rng, min(amount, int(victim.balance * 0.97)))
        if sent < SMALLEST_SCAM:
            return  # the victim has nothing left to take
        session = world.session(
            rng,
            victim,
            new_payee=not payment,
            active_call=scam.active_call,
            remote_access=scam.remote_access,
            limit_raised=scam.limit_raised,
            pasted_account=scam.pasted_account,
            name_mismatch=scam.name_mismatch,
            slower=scam.slower,
        )
        if (yield Pay(victim, collector, sent, label, "app", session)):
            world.engine.spawn(world.engine.now, move_on(world, rng, ring, collector, sent))


def share_device(world: World, ring: Ring) -> Story:
    yield ring.start
    for member in ring.members[1:]:
        member.device = ring.members[0].device
        member.device_since = world.engine.now


def start_attacks(world: World, intensity: float = 1) -> list[Ring]:
    rings = make_rings(world)
    for ring in rings:
        if PATTERNS[ring.pattern].shared_device:
            world.engine.spawn(world.start, share_device(world, ring))
    for number in range(max(60, round(len(world.people) * world.days / 1_500 * intensity))):
        world.engine.spawn(world.start, scam_story(world, rings, number))
    return rings


@dataclass(frozen=True)
class Report:
    """What the bank is told, and when. Reports arrive late, go missing, or are wrong."""

    payment_id: int
    reported_at: int


def report(rng: Random, payment_id: int, at: int, pay: Pay) -> Report | None:
    if pay.truth.kind == "scam":
        scam = SCAMS[pay.truth.scenario]
        if rng.random() < scam.reported:
            days = rng.lognormvariate(math.log(scam.report_days), 0.9)
            return Report(payment_id, at + int(days * DAY))
    elif pay.truth.kind == "normal" and pay.channel == "app" and rng.random() < 0.0005:
        # A customer who regrets an honest payment, or does not recognise it.
        return Report(payment_id, at + int(rng.lognormvariate(math.log(5), 0.9) * DAY))
    return None
