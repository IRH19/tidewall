# 0005. Agreed changes to the brief

Status: accepted, 2026-12-29

## Context

A review before Phase 0 found places where the brief contradicts itself or cannot be met as written. The memory, login profile and Redpanda changes are in [0004](0004-local-stack.md).

## Decision

1. **Login is built in Phase 1.** The brief requires role checks on every route but gives login no phase. Building it with the first route means no unprotected route ever exists.
2. **AMLworld results are reported twice.** The dataset authors note that all transactions after the main 10-day period are laundering. We trim that tail for our headline result. We also report the paper's own protocol, an untrimmed 60/20/20 split by time, because only that can be compared with arXiv 2306.16424.
3. **The Phase 0 memory gate covers infrastructure only.** The API, workers and web app do not exist yet and placeholders are banned. The full stack is measured again in Phase 1.
4. **The `justfile` lists only commands that work.** The other names in the brief arrive with the phase that needs them, as listed in [PROGRESS](../PROGRESS.md).

**Measured on 2026-12-29:** the tail in our file is 59% laundering and not 100% as the authors say. It still gives the answer away by date, so decision 2 stands. See the [report](../data/amlworld-report.md).

## Rejected

- **Only the trimmed result.** It could not be compared with any published number.
- **Commands that print "coming soon".** The brief bans dead controls.

## Consequence

The Phase 1 gate also needs a login test and a full-stack memory measurement.
