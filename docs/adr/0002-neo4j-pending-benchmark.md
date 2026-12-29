# 0002. Neo4j for relationship queries, on trial

Status: provisional, 2026-12-29. Decided by a benchmark in Phase 5.

## Context

Mule detection needs multi-hop paths, cycles and shared devices. PostgreSQL can do short hops with recursive queries, and it is already here. Neo4j has the largest memory limit in the stack, 1.5 GB.

## Decision

Include Neo4j in the `full` profile only. Nothing in the scoring path may depend on it. In Phase 5, run the same ring-detection queries on both databases and record the results here.

## Rejected for now

- **PostgreSQL only.** It is simpler, but there is no measurement yet to say it copes with rings.

## Consequence

If PostgreSQL clearly wins, we propose removing Neo4j and get 1.5 GB back. PostgreSQL stays the system of record, so the graph can always be rebuilt from it.
