# Progress

Phase 0 of 10. Updated 2026-12-29.

## Done

- Compose stack with `core`, `full` and `obs` profiles. Every container has a memory limit, a pinned digest and local-only ports.
- `just` commands for setup, start, stop, memory check, tests, lint and scans.
- CI: lint, tests, security scans, and a real start of the `core` stack from a clean checkout.
- Emoji check over files and commit messages, tested with planted emojis.
- ADRs 0001 to 0005 and the threat model draft.

## Next: Phase 1, thin slice

One payment goes from the simulator to a rule score, PostgreSQL, the outbox, Redpanda, a worker and a live row in the web app, with one trace across all steps. Also login with Keycloak (ADR 0005).

Gate: one end-to-end test, one trace screenshot, a login test, and a full-stack memory measurement.

## Commands still to come

| Command | Phase |
|---|---|
| `just seed`, `just e2e` | 1 |
| `just train`, `just evaluate` | 4 |
| `just demo` | 7 |
| `just load` | 9 |

## Measured numbers

See [evidence/phase-0](evidence/phase-0). Performance targets: not measured yet.

## Open questions

- Is 1 GB enough for Redpanda under load? Phase 9 decides.
- Should third-party images be scanned in CI? They carry findings we cannot fix ourselves. Decide before Phase 9. Images we build are scanned from Phase 1.
- Which licence should the repository have? Decide before it becomes public.
- AMLworld uses the Community Data License Agreement, Sharing, version 1.0. Read the full terms before Phase 2.
