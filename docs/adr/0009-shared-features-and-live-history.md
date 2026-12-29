# 0009. One feature module, fed by memory offline and by Valkey live

Status: accepted, 2026-12-29

## Context

A model trained on features that differ slightly from the live ones fails quietly. Features must use only what happened before the payment, also when events arrive late, twice or out of order.

## Decision

`app/features.py` defines all 39 features once, in plain Python. It takes a payment and the past transfers of its two accounts, and does not know where they come from. Offline, `ml/features.py` plays the transfers in time order from memory. Live, `app/history.py` reads them from Valkey in one round trip.

Valkey keeps the transfers themselves, ordered by the time of the payment, and no running totals. Writing one twice, late or in any order gives the same history, so workers need no memory of what they have seen.

A new process, `history-worker`, writes the history from the events on `payments.scored`. PostgreSQL stays the source of truth: the worker fills an empty Valkey from the decisions, and after a restart it writes the last hour again. A marker tells an empty store from an account without payments.

History means at most 30 days and 200 transfers per account. This is part of what the features mean, and it is the same offline.

All workers share one loop. An event that cannot be processed goes to `payments.scored.dead` with the kind of error, and `just replay` sends it back to the worker that refused it. The relay registers the event schemas in Redpanda's registry, which refuses a version that cannot read stored events. A test does the same in CI.

## Rejected

- **Running totals per window in Valkey.** Faster to read, but wrong after a repeated or late event.
- **Features in SQL offline and in Python live.** Two definitions drift apart.
- **A feature store product.** One more service to run, for one module of code.
- **Filling the history inside the API.** A slow Valkey would then slow the decision.

## Consequences

- A payment is in the history a moment after its decision, not at once. Two payments in the same instant do not see each other.
- If the worker stops while Valkey runs, features grow old and decisions are not marked. Phase 9 must watch how far the worker is behind.
- Held and blocked payments count as sent until Phase 7 records how each one ended.
