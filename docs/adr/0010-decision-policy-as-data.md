# 0010. The decision policy is versioned data

Status: accepted, 2026-12-29

## Context

Rules and thresholds change more often than code. Every decision must be explainable and repeatable later. A rule field must never run code.

## Decision

A policy is one JSON document in the `policies` table: rules with points, thresholds, and a table that turns the scam band and the mule band into an action. A rule compares one named feature with one value, using `eq`, `gte` or `lte`. Nothing else is possible, and an unknown feature or operator is refused.

A stored policy never changes. A change or a rollback is a new version with the time it takes effect. The service role can only read policies.

Each decision stores its features, feature version, policy version, mule band with its age, and whether it was degraded. A test decides stored payments again and gets the same score, action and reasons.

A policy that blocks on a score is refused when it is loaded. BLOCK needs a confirmed mule account, or a hard rule. Version 1 has one hard rule, and it holds.

The thresholds are the cheapest ones on the training period, given the costs in `config/costs.toml`. Those costs are planning assumptions. The [policy report](../data/policy-report.md) shows what other thresholds would cost.

**Without history** the payment is decided from the request alone and marked `degraded`. Payments of RM 5,000 or more are then held at the score that normally only warns. After a failure the API leaves Valkey alone for one second, so an outage adds almost no waiting.

## Rejected

- **A rule language or expressions.** More power than the rules need, and a way to run code.
- **Rules in Python.** Phase 1 did this. A change needed a deployment, and old decisions could not be repeated.
- **Refusing payments when Valkey is down.** It stops honest customers to avoid a lower chance of catching a scam.

## Consequences

- Only a migration can add a policy until Phase 8 adds approval by a second person, a backtest and a screen.
- Nothing fills `mule_risks` yet. Phase 5 adds scores, and Phase 7 adds confirmed accounts.
- The rate limit is counted in Valkey, so it is off while Valkey is down. The connection and size limits stay on.
