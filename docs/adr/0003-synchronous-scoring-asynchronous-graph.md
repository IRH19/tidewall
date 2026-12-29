# 0003. Scoring is synchronous, the graph is asynchronous

Status: accepted, 2026-12-29

## Context

A payment needs an answer before it completes. The target is p95 under 100 ms. Graph queries and graph neural networks take a variable time that grows with the neighbourhood.

## Decision

The scoring API makes one Valkey round trip, runs rules and one in-process model, reads a precomputed mule score, and commits the decision, the feature snapshot and an outbox row in one PostgreSQL transaction. Workers do everything else after the outbox is published.

## Rejected

- **Graph queries while scoring.** One large neighbourhood would break the latency target, and Neo4j being down would stop payments.
- **Publishing straight to Redpanda from the API.** A crash between the commit and the publish would lose the event.

## Consequence

A mule score can be slightly old, so its age is stored and shown. If PostgreSQL is down the API returns 503, because an unrecorded decision must never be returned.
