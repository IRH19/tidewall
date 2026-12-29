# Tidewall

Real-time scam and mule account detector on synthetic data. Read [docs/PROGRESS.md](docs/PROGRESS.md) first: it says what is done, what is next and what is still open.

## Commands

`just setup`, `just up [core|full|obs]`, `just down`, `just reset`, `just seed`, `just live`, `just data`, `just train`, `just evaluate`, `just amlworld`, `just replay`, `just stats`, `just test`, `just lint`, `just scan`

## Conventions

- Work one phase at a time. At each gate stop, show evidence and wait for "go".
- The full brief is `SPEC.md`, a local file that is not in git. Agreed changes to it are in the ADRs.
- Write the smallest code that fully solves the task (Ponytail, level full). Mark shortcuts as `shortcut: <the limit>, <when to upgrade>`.
- No emojis anywhere, including commits and pull requests. `just lint` checks this.
- Never invent a number. Record the command, date, commit and hardware, or write "not measured yet".
- Every container needs a memory limit, a version with digest, and ports bound to 127.0.0.1. `tests/test_compose.py` checks this.
- Documented commands must work in PowerShell. Host ports stay below 49152, because Windows reserves random ports above it.
- Models and features read only `visible/` data. `truth/` is for evaluation.
- Features are defined only in `app/features.py`. When one changes its meaning, raise `FEATURE_VERSION`.
- A policy in `migrations/policies/` never changes. Add the next version with a migration.
- A model in `app/scam_models/` never changes. Add the next number, and a policy that names it.
- A changed event needs the next file in `app/event_schemas/`.
- Money is an integer in minor units plus a currency code. Store UTC.
- Small Conventional Commits. `main` always runs.
- Decisions go in `docs/adr/`. The display name is set only in `config/product.env`.
