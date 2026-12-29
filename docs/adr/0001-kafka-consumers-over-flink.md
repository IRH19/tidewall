# 0001. Plain Kafka consumers instead of Flink

Status: accepted, 2026-12-29

## Context

Features need windows from 5 minutes to 7 days, handled by event time, on a laptop where the whole stack must stay under 8 GB.

## Decision

Use Python consumers on the Kafka API and keep window state in Valkey. Delivery is at least once, so every consumer is idempotent on event ID.

## Rejected

- **Flink.** It gives event-time windows and exactly-once state, but needs a job manager and task managers on the JVM, which do not fit beside the rest of the stack.
- **Kafka Streams.** It is JVM only, so features would be defined twice: once in Java for serving and once in Python for training.

## Consequence

We write late-event and duplicate handling ourselves and must test it. A Flink port with a parity test stays a stretch goal.
