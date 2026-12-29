# Scam model, version 1

Gives the probability that a customer will report a payment as a scam. All numbers are in the [evaluation report](scam-report.md), which `just evaluate` writes. Why it is built this way: [ADR 0011](../adr/0011-scam-model.md).

## What it is for

It decides whether a transfer from the app is allowed, warned about or held, before the money leaves. It never blocks a payment, and a person looks at every held one. It does not look for mule accounts. That is Phase 5.

## How it was made

- XGBoost trees on the 39 [shared features](../adr/0009-shared-features-and-live-history.md), trained on the CPU.
- Trained on the training period, with the scam reports that had arrived when the validation period ended. The truth is never used, although the simulator knows it.
- Settings, calibration and thresholds come from the validation period. The test period was opened after they were fixed, and nothing was changed afterwards.
- Seven features can only raise the score when they get riskier: call, remote access, raised limit, wrong name, pasted number, new device and share of the balance.
- Never used: nationality, race, religion, gender, address, name, or the customer group.

## What the results mean

- **Better than the rules.** With alerts on 0.5% of transfers it finds 76.4% of scams. The rules find 29.0%.
- **Also on new scam types.** It finds 74.1% of the two types it never saw. They still share the same simulated world, so real new scams will be harder.
- **Fewer honest customers stopped.** 11.5% of house deposits instead of 80.8%. One in three night emergencies is still stopped, and so are 17.4% of old accounts that wake up. That is worse than the 5.2% of the rules.
- **The history matters most.** Without it the PR-AUC falls from 0.751 to 0.189. That is why the rules decide when the history is missing.
- **The probability is too low in the middle.** Between 3% and 10%, 13.5% were reported and 26.7% were scams. Use it to rank and with the thresholds, and do not read it as an exact chance.
- **Weakest on small scams.** It stops 66.7% of false online shops, which take small amounts.

## Limits

- Simulated data only. The attacks and the features were written by the same people, so a real bank would see lower results.
- 365 scams in the test period, and some slices hold fewer than 20. Differences between small groups can be chance.
- The data is close to too easy. Trees with perfect labels reach 0.799 in the [data report](../data/simulator-report.md), and the check there fails above 0.8.
- The thresholds rest on assumed costs in `config/costs.toml`.

## Make the next version

1. Run `just train`. It writes `data/models/scam-candidate.json`, registers it in `data/mlflow` and prints the cheapest thresholds.
2. Compare it: `just evaluate --model data/models/scam-candidate.json --out reports`.
3. Copy it to `app/scam_models/2.json`. A model file never changes, and old ones stay.
4. Add the next policy in `migrations/policies/` with its version, SHA-256 and thresholds, and a migration.

Approval by a second person and shadow mode arrive in Phase 8.
