# Progress

Phase 4 of 10. Updated 2026-12-29.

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
- `just amlworld` downloads HI-Small with your own Kaggle sign-in and reports the label balance per day and both splits. The tail is 59% laundering, not 100% as the publisher says. See the [data sheet](data/amlworld.md).

**Phase 3, features and decisions.** One feature module for training and live use (ADR 0009), a versioned decision policy (ADR 0010), and a tested answer to every failure that can happen so far.

- 39 features. A test plays the same payments offline and through the live path, and the values are equal.
- Rules, thresholds and the action table are data. Stored decisions can be repeated with the same result.
- Warn and hold thresholds chosen from written cost assumptions. See the [policy report](data/policy-report.md).
- Degraded mode without Valkey, rate, size and connection limits, dead letter topic with `just replay`, and event schemas in a registry with a compatibility test.

**Phase 4, scam model.** A calibrated XGBoost model decides, and the rules take over when it fails (ADR 0011).

- With alerts on 0.5% of transfers it finds 76.4% of scams, and the rules find 29.0%. See the [evaluation report](models/scam-report.md) and the [model card](models/scam.md).
- `just train` compares 16 settings of two libraries with rules and logistic regression, using only reports that had arrived. MLflow keeps the record.
- Policy version 2 names the model by version and hash. Decisions store the probability and can be repeated.
- The tree baselines of Phase 3 were too weak and are corrected in the [data report](data/simulator-report.md).

## Next: Phase 5, mule detection

Not started. Waits for approval.

## Moved to a later phase

| What | Phase | Why |
|---|---|---|
| Shadow mode, approval by a second person, drift alerts | 8 | Until then a model needs a policy and a migration |
| Ablation without graph features | 5 | There are no graph features yet |
| Graph panel that explains a Neo4j outage and shows the age of the mule score | 6 | No such screen yet. Decisions already store the age, and scoring never uses Neo4j |
| Approval, backtest and rollback screen for policies | 8 | Until then a policy needs a migration |
| Alert when the history worker is behind | 9 | Until then old history is not noticed |
| Time partitions and retention for large tables | 9 | The tables are small, and partitions change the idempotency key |
| Tailwind and the component library | 6 | One screen does not need them |

## Commands still to come

| Command | Phase |
|---|---|
| `just demo` | 7 |
| `just load` | 9 |

## Measured numbers

See the [simulated data report](data/simulator-report.md), the [policy report](data/policy-report.md), [evidence/phase-0](evidence/phase-0), [evidence/phase-1](evidence/phase-1), [evidence/phase-2](evidence/phase-2), [evidence/phase-3](evidence/phase-3) and [evidence/phase-4](evidence/phase-4). Performance targets: not measured yet.

## Open questions

- Is the simulated data hard enough? Trees with perfect labels reach 0.799, just under the limit of 0.8.
- Is 1 GB enough for Redpanda under load? Phase 9 decides.
- Should third-party images be scanned in CI? They carry findings we cannot fix ourselves. Decide before Phase 9.
