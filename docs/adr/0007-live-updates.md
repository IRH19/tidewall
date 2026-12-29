# 0007. Live updates use server-sent events and PostgreSQL notifications

Status: accepted, 2026-12-29

## Context

A new alert must appear without a reload, and none may be skipped when a connection drops.

## Decision

The alert worker inserts the alert and sends a PostgreSQL `NOTIFY` in the same transaction. The API listens, wakes its open streams, and each stream reads every alert after the last sequence number it sent. The browser repeats that number when it reconnects. A stream also checks every 10 seconds, so a lost notification only delays an alert.

One lock in the worker makes sequence numbers visible in order. Without it a stream could pass number 8 while number 7 was still being committed, and never show it.

## Rejected

- **The API reads Redpanda itself.** Every API process would need its own consumer group, and could show an alert before it is stored.
- **WebSockets.** Traffic goes one way only, and the browser reconnects server-sent events by itself.

## Consequence

The lock limits alert writing to one transaction at a time. Phase 9 measures whether that matters.
