# 0008. Our own simulator, with the answers kept apart

Status: accepted, 2026-12-29

## Context

Scams where the victim approves the payment have no public data set. Simulated data is easy to get wrong: a model can score well by finding traces of the generator.

## Decision

The simulator runs small stories in time order over shared accounts and balances, using only the Python standard library. The same code fills the training data and drives the live demo, so both show the same world.

Files a model may read and files with the answers sit in separate folders. The bank's knowledge is its own table with its own dates, so training can use only what was known at that time.

`just data` fails when a check finds a leak or a result that is too good. Two scam types and two mule patterns occur only in the test period.

Offline work lives in `ml/` with its own dependency group. The app image does not contain it.

## Rejected

- **PaySim.** Its balance columns give the answer away.
- **Labels as a column on the payment.** Nothing would stop a model from training on reports that had not arrived yet.
- **Drawing each payment on its own.** Fast, but money would not flow, so mule patterns would have no real balances behind them.
- **Sending `truth` to the API in live mode.** The live system would then carry the answers.

## Consequence

A full data set takes about a minute to build on one core. Since Phase 3 the leakage checks use the shared features ([ADR 0009](0009-shared-features-and-live-history.md)).
