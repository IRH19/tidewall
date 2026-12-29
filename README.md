# Tidewall

Tidewall scores bank transfers in real time. It answers two separate questions: is this customer being tricked right now, and is the receiving account passing on stolen money?

**Status: Phase 0 of 10, foundation.** The local infrastructure, checks and design records exist. There is no scoring, web app or model yet. See [docs/PROGRESS.md](docs/PROGRESS.md).

Tidewall is an independent portfolio project. It has no link to any bank or regulator and uses synthetic data only. Results on synthetic data do not prove performance at a real bank.

## Why

Many scams now persuade the victim to approve the payment, so the login, device and PIN are all genuine. The money then moves on through mule accounts within minutes. In October 2026 Bank Negara Malaysia said that [selected banks will pilot industry-wide fraud alerts in the first half of 2027](https://www.bnm.gov.my/-/g-spch-ifctf26).

## Run it on Windows

You need 16 GB of RAM, Git, and Docker Desktop on WSL2.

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

`just setup` writes random passwords to `.env`, which stays out of git. `just stats` prints the memory each container uses and fails if anything is unhealthy or over budget.

| Command | What it does |
|---|---|
| `just up` | Starts PostgreSQL, Valkey, Redpanda and Keycloak |
| `just up full` | Adds Neo4j and the monitoring tools |
| `just up obs` | Starts the monitoring tools only |
| `just down` | Stops everything and keeps the data |
| `just reset` | Stops everything and deletes the local data |
| `just test` | Runs the tests |
| `just lint` | Checks style and the no-emoji rule |
| `just scan` | Runs the security scans |

| Service | Address | User |
|---|---|---|
| Keycloak | http://localhost:8080 | `admin` |
| Grafana | http://localhost:3001 | `admin` |
| Neo4j | http://localhost:7474 | `neo4j` |
| PostgreSQL | `localhost:15432` | `app` |
| Valkey | `localhost:16379` | password only |
| Redpanda (Kafka API) | `localhost:19092` | none, local only |

Every port listens on this computer only.

## Known limits

- Local use only: Keycloak runs over plain HTTP and Redpanda has no authentication.
- The passwords in `.env` are fixed when the data volumes are first created. After a new clone or a new `.env`, old volumes no longer open and Keycloak fails to start. Run `just reset`, then `just up`.
- Measured on one laptop. The numbers are in [docs/evidence/phase-0](docs/evidence/phase-0).
