# Phase 0 evidence

Hardware: Ryzen 7 7735HS, 16 GB RAM, Windows 11, Docker Desktop on WSL2 with a 9 GB limit. All runs on 2026-12-29.

| Check | Result | How |
|---|---|---|
| Clean clone starts with the README commands | Pass, `core` then `full`, commit `ed31c76` | `just setup`, `just reset`, `just up`, `just up full` in PowerShell |
| Memory within budget, infrastructure only | Pass, see [full-stack.txt](full-stack.txt) | `just stats` |
| Broker killed while writing | 2,937,078 acknowledged messages, 0 missing after restart | `rpk topic produce --acks=-1`, `docker kill`, then compared acknowledged with stored messages |
| Telemetry reaches its stores | Trace in Tempo, log in Loki, metric in Prometheus | One OTLP message of each kind sent to the collector |
| Keycloak's database user cannot open `app` | Refused | `psql -U keycloak -d app` |
| Scanners catch planted problems | Gitleaks and Semgrep both failed as they should | A fake token and a command injection in a throwaway repo |

The memory was measured with no load. The scoring API, workers and web app do not exist yet, so the full stack is measured again in Phase 1. The broker test covers a killed process, not a power cut. It was run by hand; an automated version belongs to the Phase 9 chaos tests.
