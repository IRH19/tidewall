# Threat model

Version 1, 2026-12-29, reviewed with Phase 3. Covers the planned system. Update it in Phase 9. "Planned" means not built yet.

## What we protect

1. The decision on each payment, and proof of how it was made.
2. Account restrictions, because a wrong one harms a real customer.
3. Personal data and account numbers.
4. Rules, thresholds and models, because knowing them helps an attacker avoid them.
5. Labels, because future models learn from them.

## Trust boundaries

1. Bank channel or simulator to the scoring API.
2. Browser to the web app and API.
3. Services to PostgreSQL, Valkey, Redpanda and Neo4j.
4. Case facts to the language model.
5. Developer and CI to the running system.

## Who might attack

Scammers who can send payments, mule account holders, a dishonest or careless employee, a stolen analyst session, and a compromised dependency.

## Threats

| ID | Type | Threat | Control | Phase | Status |
|---|---|---|---|---|---|
| S1 | Spoofing | A caller pretends to be a bank channel | Client credentials for services, one role per client | 1 | In place |
| S2 | Spoofing | A stolen analyst session is reused | 5-minute access tokens, encrypted HttpOnly cookie, PKCE, origin check on sign-out | 1 | In place |
| T1 | Tampering | A payment is replayed or changed under the same key | Idempotency key bound to a hash of the body, 409 on mismatch | 1 | In place |
| T2 | Tampering | An insider edits or deletes audit history | Append-only role, hash chain, verify command | 8 | Planned |
| T3 | Tampering | False reports poison the training labels | Reports kept apart from the truth, each with its arrival date. Drift alerts, no automatic retraining | 2, 4, 8 | Partly |
| T4 | Tampering | A payment reference carries instructions for the language model | Delimit and shorten input, check output against facts, model has no tools | 7 | Planned |
| T5 | Tampering | A dependency or image is replaced | Lockfile, digests, scans in CI | 0 | In place |
| T6 | Tampering | A rule field runs code | Rules are data with three operators, and a policy with anything else is refused. The service role cannot write policies | 3 | In place |
| T7 | Tampering | Someone who can write to Valkey changes the history behind a decision | Password, local port only. The decision keeps the values it used, and PostgreSQL can rebuild the history | 3 | Partly |
| T8 | Tampering | The model file is swapped or damaged | The policy names its SHA-256. Another file is never used, and the rules decide | 4 | In place |
| R1 | Repudiation | An analyst denies restricting an account | Actor, reason and time in the audit log | 8 | Planned |
| I1 | Information | Account numbers leak through logs, traces or Kafka keys | Account numbers stored as keyed hashes plus the last 4 digits. A test searches logs, traces and events for them | 1, 3 | In place |
| I2 | Information | A customer learns the detection logic from a warning | Fixed warning texts, no scores or thresholds in customer responses | 7 | Planned |
| I3 | Information | An attacker probes the model with many small payments | Rate limit per client, no score in the response. Alert on probing patterns in Phase 9 | 3, 9 | Partly |
| I4 | Information | Keycloak's database user reads payment data | Own role and database, no connect right on `app` | 0 | In place |
| I5 | Information | Passwords reach git | Random local `.env`, ignored by git, Gitleaks in CI | 0 | In place |
| D1 | Denial | A flood of requests stops scoring | 1,000 payments per second per client, 16 KB per request, 200 connections | 3 | In place |
| D2 | Denial | One dependency fails and stops payments | Degraded modes, each with a test, also for a missing, broken or slow model | 3, 4 | In place |
| D3 | Denial | One container uses all the memory | Memory limit on every container, checked by a test | 0 | In place |
| E1 | Elevation | An analyst calls a manager's route directly | Role check on every API route, with a test that finds unprotected routes | 1 | In place |
| E2 | Elevation | Someone approves their own change | Maker-checker enforced on the server and in the database | 8 | Planned |
| E3 | Elevation | A process escapes its container | No new privileges, non-root users and read-only filesystems | 0, 9 | Partly |

## Accepted for now

- A signed-out access token still works on the API until it expires, at most 5 minutes. The browser never holds that token.
- A caller can make the API refetch Keycloak's signing keys by sending tokens with unknown key IDs. The API is reachable only inside the container network, and the rate limit does not cover requests without a valid token.
- The rate limit is counted in Valkey. While Valkey is down, only the size and connection limits work.
- The dead letter topic keeps bad events as they came. Our own events hold no account numbers.
- The service role can insert decisions and alerts but cannot change or delete them. The hash chain that proves it arrives in Phase 8.

## Accepted for local use only

- Traffic between containers is not encrypted, and Redpanda has no authentication. All ports listen on 127.0.0.1. This must change before any public deployment.
- Prometheus, Tempo, Loki and the collector have no login, so any program on the laptop can read them. They must never hold personal data.
