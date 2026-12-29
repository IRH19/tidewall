# Phase 3 evidence

Hardware: Ryzen 7 7735HS, 16 GB RAM, Windows 11, Docker Desktop on WSL2 with a 9 GB limit. All runs on 2026-12-29.

## Gate

The gate is a passing parity test, and a test for every failure in section 3 of the brief.

| Promise | Test |
|---|---|
| Offline and live features are equal, events in order | `test_parity_when_events_arrive_in_order` |
| The same when every event arrives twice and in random order | `test_parity_when_events_arrive_late_twice_and_in_any_order` |
| The same through the whole path: API, PostgreSQL, worker, Valkey | `test_live_features_equal_offline_ones_and_decisions_replay` |
| Valkey down: request fields only, marked degraded, no waiting | `test_valkey_down_is_marked_and_does_not_slow_payments` |
| Valkey down: large payments held sooner | `test_a_large_payment_is_held_sooner_without_history` |
| Valkey emptied: not mistaken for accounts without payments | `test_an_emptied_store_is_not_mistaken_for_no_history` |
| Redpanda down: events wait | `test_events_wait_while_redpanda_is_down` |
| Neo4j down: scoring has no link to it | `test_scoring_does_not_depend_on_the_graph_or_the_queue` |
| The mule risk is used and stored with its age | `test_mule_risk_is_used_and_kept_with_its_age` |
| PostgreSQL down: 503 and no decision | `test_no_decision_without_the_database` |
| Duplicate request: first answer. Other body: 409 | `test_repeated_request_returns_the_first_decision` |
| Bad events move aside and can be replayed | `test_hopeless_events_move_aside_and_can_be_replayed` |

**Two parts wait for what they need.** The failing model comes with the model in Phase 4. The graph panel that explains a Neo4j outage comes with that screen in Phase 6.

## Tried on the real stack

Containers were stopped one at a time while payments were sent. `just up full`.

| Check | Result |
|---|---|
| Migration over the database of Phase 1 and 2 | All 2,503 old decisions kept, and the history filled from them |
| Valkey stopped | Risky payment held, ordinary one allowed, both marked degraded. Normal again after the restart |
| Valkey killed with `kill -9` | 1,692 accounts with history before and after |
| Neo4j stopped | Payment decided, not degraded |
| Redpanda stopped | Two payments decided, two events waiting. All sent 3 s after its restart began, and every warned or held payment got its alert |
| PostgreSQL stopped, one payment repeated with the same key | 200, then only 503, then 200 with the same decision. One row stored |
| An unreadable event | Refused by both workers, moved aside, workers stayed healthy |
| Live world for 40 s | 206 payments, at most 0.02 s behind |
| Browser tests | 5 of 5 pass |
| Memory, `just stats` | 2,723 MiB used, limits add up to 7,424 MiB |
| 300 payments, one after another, `just up full` | Median 6.8 ms, p95 8.8 ms, slowest 51.5 ms, seen by the caller. This is not a load test. Phase 9 does that |

![Alerts page with the new reasons and a payment decided without history](alerts-desktop-light.png)

## Detection

Test period, when 0.5% of transfers may raise an alert. Commit `68b6ffa`, [data report](../../data/simulator-report.md).

| Rules | Known scams found | Held-out scams found |
|---|---:|---:|
| Phase 1, four fixed rules | 9.2% | 1.4% |
| Phase 3, policy version 1 | 33.0% | 23.1% |

At the thresholds in use, 3.9% of transfers are warned or held, and 60.8% of scams are among them. The cost to honest customers is real: 82.6% of house deposits and 50.1% of night emergencies are interrupted. The model in Phase 4 has to do better there.

## What the checks caught

- Replaying one bad event doubled it every time, because two workers refused it and each saw both copies. A replayed event now goes only to the worker that refused it.
- Valkey could lose its latest history when killed, and nothing would have noticed. It now writes an append-only file.
- Many first-time payers in a day, which sounds like a mule, points away from scams in this data. Shops look the same. It is a feature, and not a rule.
