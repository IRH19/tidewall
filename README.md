# Tidewall

Tidewall scores bank transfers in real time. It answers two separate questions: is this customer being tricked right now, and is the receiving account passing on stolen money?

**Status: Phase 4 of 10, the scam model.** A simulator plays ordinary life, six kinds of scam and eight kinds of mule ring. A trained model scores each payment from 39 features, a versioned policy turns the score into an action, and warned or held payments appear live in the web app. There is no mule detection or case handling yet. See [docs/PROGRESS.md](docs/PROGRESS.md).

![Alerts page: held and warned payments, each drawn as a path from sender to receiver](docs/evidence/phase-1/alerts-desktop-dark.png)

Tidewall is an independent portfolio project. It has no link to any bank or regulator and uses synthetic data only. Results on synthetic data do not prove performance at a real bank.

## Why

Many scams now persuade the victim to approve the payment, so the login, device and PIN are all genuine. The money then moves on through mule accounts within minutes. In October 2026 Bank Negara Malaysia said that [selected banks will pilot industry-wide fraud alerts in the first half of 2027](https://www.bnm.gov.my/-/g-spch-ifctf26).

## Run it on Windows

You need 16 GB of RAM, Git, Node.js 24, and Docker Desktop on WSL2.

1. Install the two command-line tools, then open a new PowerShell window.

   ```powershell
   winget install --id Casey.Just --exact --source winget
   winget install --id astral-sh.uv --exact --source winget
   ```

2. Give WSL enough memory. Put these two lines in `%USERPROFILE%\.wslconfig`, run `wsl --shutdown`, and start Docker Desktop again.

   ```ini
   [wsl2]
   memory=9GB
   ```

3. Clone and start.

   ```powershell
   git clone https://github.com/IRH19/tidewall.git
   cd tidewall
   just setup
   just up
   just stats
   ```

4. Open http://localhost:3000 and sign in as `analyst`. The password is `DEMO_PASSWORD` in `.env`.

5. Send a risky payment and watch it appear.

   ```powershell
   just seed
   ```

6. Or run a small simulated world for two minutes. One simulated hour passes every second.

   ```powershell
   just live
   ```

`just setup` writes random passwords to `.env`, which stays out of git. `just stats` prints the memory each container uses and fails if anything is unhealthy or over budget.

| Command | What it does |
|---|---|
| `just up` | Starts the app with PostgreSQL, Valkey, Redpanda and Keycloak |
| `just up full` | Adds Neo4j, tracing and the monitoring tools |
| `just up obs` | Starts the monitoring tools only |
| `just seed 5` | Sends 5 risky payments. Add `--ordinary` for harmless ones |
| `just live 60` | Runs a simulated world for 60 seconds. Add `--speed 7200` or `--seed 7` |
| `just data` | Builds the simulated data set, checks it for leaks and writes the [data report](docs/data/simulator-report.md) and the [policy report](docs/data/policy-report.md) |
| `just train` | Trains the scam model on that data and registers it as a candidate |
| `just evaluate` | Compares the model with the rules and writes the [evaluation report](docs/models/scam-report.md) |
| `just amlworld` | Downloads and checks IBM AMLworld with your own Kaggle sign-in. [Read this first](docs/data/amlworld.md) |
| `just replay` | Sends events that a worker could not process back to it |
| `just down` | Stops everything and keeps the data |
| `just reset` | Stops everything and deletes the local data |
| `just test` | Runs the tests, with real PostgreSQL, Valkey and Redpanda in containers |
| `just e2e` | Runs the browser tests against `just up full` |
| `just lint` | Checks style, types and the no-emoji rule |
| `just api-types` | Regenerates the API schema and the web client types |
| `just scan` | Runs the security scans |

| Service | Address | User |
|---|---|---|
| Web app | http://localhost:3000 | `analyst`, or `visitor` to see a refusal |
| Keycloak | http://localhost:8080 | `admin` |
| Grafana | http://localhost:3001 | `admin` |
| Neo4j | http://localhost:7474 | `neo4j` |
| PostgreSQL | `localhost:15432` | `app` |
| Valkey | `localhost:16379` | password only |
| Redpanda (Kafka API) | `localhost:19092` | none, local only |

Every port listens on this computer only.

## Data

- [Simulated data](docs/data/simulator.md) for scams, with a [report](docs/data/simulator-report.md) of its distributions, leakage checks and simple baselines.
- [IBM AMLworld HI-Small](docs/data/amlworld.md) for mule accounts, under its own licence. It is not part of this repository.

The two are never mixed, and neither says how a model would do at a real bank.

## The scam model

On the simulated test period, when 0.5% of transfers may raise an alert:

| | Scams found | Scam types it never saw | False alarms per scam |
|---|---:|---:|---:|
| Rules only | 29.0% | 23.1% | 4.0 |
| Scam model | 76.4% | 74.1% | 0.9 |

The [model card](docs/models/scam.md) says what it is for and where it is weak. The [evaluation report](docs/models/scam-report.md) has ranges, slices and the worst mistakes.

## When something fails

| What is down | What happens to payments |
|---|---|
| Valkey | Decided from the request alone, marked as degraded. Large payments are held sooner |
| The scam model | Decided by rules only, marked as degraded |
| Redpanda | Decided as usual. Events wait in PostgreSQL and go out later |
| Neo4j | No effect |
| PostgreSQL | Refused with 503, because every decision must be recorded. A retry with the same key is safe |

Each row has a test. See the evidence of [Phase 3](docs/evidence/phase-3) and [Phase 4](docs/evidence/phase-4).

## Known limits

- Local use only: Keycloak runs over plain HTTP and Redpanda has no authentication.
- The passwords in `.env` are fixed when the data volumes are first created. After a new clone or a new `.env`, old volumes no longer open and Keycloak fails to start. Run `just reset`, then `just up`.
- Keycloak imports its settings once. After a change to `config/keycloak/realm.json`, run `just reset`.
- The model still stops one in three real night emergencies, and its probabilities are too low in the middle range. The costs behind its thresholds are assumptions.
- Measured on one laptop. The numbers are in [docs/evidence](docs/evidence).

## Licence

The code is under the [MIT License](LICENSE). The two fonts in `config/keycloak-theme` are under the SIL Open Font License 1.1, and their licence files sit next to them.
