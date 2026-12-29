# Progress

Phase 2 of 10. Updated 2026-12-29.

## Done

**Phase 0, foundation.** Compose stack, `just` commands, CI, emoji check, ADRs 0001 to 0005, threat model draft.

**Phase 1, thin slice.** One payment goes from the simulator to a rule score, PostgreSQL, the outbox, Redpanda, a worker and a live row in the web app, as one trace.

- Scoring API with an idempotency key, a role check on every route, and account numbers stored only as keyed hashes plus the last 4 digits.
- Outbox relay and alert worker. Delivery is at least once, and a repeated event opens one alert.
- Alerts page with sign-in through Keycloak (ADR 0006) and live updates (ADR 0007).
- Migrations with a tested rollback. API schema and web client types generated from the code and checked for drift.
- CI also runs the browser tests and scans the images we build.

**Phase 2, data.** A seeded simulator, its data set with late labels, leakage checks, a data sheet and a report (ADR 0008).

- Ordinary life with ten honest cases that look bad, six scam types and eight mule patterns. Two scam types and two mule patterns occur only in the test period.
- `just live` plays the same world through the running stack. The answers never reach the API.
- `just data` builds the data set and fails when a check finds a leak. See the [report](data/simulator-report.md).
- `just amlworld` downloads HI-Small with your own Kaggle sign-in and reports the label balance per day and both splits.

## Still open in Phase 2

AMLworld has not been downloaded, so its label balance is not measured yet. The steps are in the [data sheet](data/amlworld.md).

## Next: Phase 3, features and decisions

Not started. Waits for approval.

## Moved to a later phase

| What | Phase | Why |
|---|---|---|
| Event schema registry with a compatibility check in CI | 3 | There is one event with one version so far |
| Dead letter topic and replay | 3 | Until then an unreadable event stops the alert worker |
| Tailwind and the component library | 6 | One screen does not need them |

## Commands still to come

| Command | Phase |
|---|---|
| `just train`, `just evaluate` | 4 |
| `just demo` | 7 |
| `just load` | 9 |

## Measured numbers

See the [simulated data report](data/simulator-report.md), [evidence/phase-0](evidence/phase-0), [evidence/phase-1](evidence/phase-1) and [evidence/phase-2](evidence/phase-2). Performance targets: not measured yet.

## Open questions

- Is 1 GB enough for Redpanda under load? Phase 9 decides.
- Should third-party images be scanned in CI? They carry findings we cannot fix ourselves. Decide before Phase 9.
