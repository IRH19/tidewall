# 0004. Local stack: memory, profiles and durability

Status: accepted, 2026-12-29

## Context

The reference laptop has 16 GB of RAM (15.2 GB usable). WSL2 takes half of that by default, 7.6 GB, which leaves almost nothing above the limits planned for the full stack. The brief gave no budget to the simulator or the load tester, left login out of the `core` profile, and did not mention that the Redpanda image starts without fsync.

## Decision

**Memory.** WSL2 gets 9 GB. All limits together must stay within 8 GiB.

| Part | Limit, MiB |
|---|---|
| Redpanda | 1024 |
| PostgreSQL | 768 |
| Valkey | 384 |
| Neo4j | 1536 |
| Keycloak | 768 |
| Monitoring, five containers | 1024 |
| Reserved: scoring API 512, workers 768, web 512 | 1792 |
| Reserved: simulator 256, load tester 256 | 512 |
| **Total** | **7808** |

**Profiles.** Keycloak is in `core`, because every route needs a role check. Services verify tokens locally with cached keys, so load tests do not measure Keycloak.

**Durability.** Redpanda runs with fsync on, developer mode off and write caching off. The image default acknowledges writes before they are on disk.

**Versions.** Every image is pinned by version and digest.

## Rejected

- **The WSL2 default of 7.6 GB.** It leaves too little for the kernel and Docker itself.
- **Redpanda `dev-container` mode.** It is faster, but it would make the zero-lost-events target meaningless.
- **PostgreSQL 19.0.** It is a first major release. 18.7 is supported and has had fixes.

## Consequence

- Redpanda warns at start-up that 800 MB is below its recommended 1 GiB. It runs, and Phase 9 load tests decide whether to raise it.
- Other WSL2 containers on the same computer share the 9 GB. Stop them before load tests.
- The write caching setting applies when the Redpanda volume is first created. Changing it later needs `rpk cluster config set`.
