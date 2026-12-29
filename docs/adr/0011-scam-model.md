# 0011. A calibrated XGBoost model, served inside the API

Status: accepted, 2026-12-29

## Context

The rules find 29.0% of scams when 0.5% of transfers may raise an alert, and they interrupt most house deposits. The brief asks for LightGBM or XGBoost, chosen on validation, calibrated and explained. Payments must go on when the model fails, and every decision must be repeatable.

## Decision

**XGBoost.** On validation the best XGBoost setting reaches a PR-AUC of 0.265 and the best LightGBM setting 0.257. With 200 reported scams that is a tie. Safety decides: a crafted model file can make LightGBM write out of bounds while it computes SHAP values (GHSA-fhjh-xqqj-cjf5, no fix yet), and computing SHAP values from a model file is exactly what the API does. LightGBM stays in `just train` for the comparison, where it never loads a file.

**Labels as the bank knew them.** Settings are compared with the reports that had arrived when the training period ended. The final model uses those that had arrived when validation ended. It is calibrated with two numbers (Platt scaling), because a few hundred scams cannot support more.

**A policy names its model.** Policy version 2 holds the model's version, SHA-256 and two thresholds. The model replaces the points. Hard rules and the action table still apply, and a model can never block. Each decision keeps the model version and the probability, and a test repeats stored decisions with the same result.

**Rules when the model fails.** The API gives the model 50 ms. When it is too slow it is left alone for one second. When the file is missing, broken or not the one that the policy names, it is never used. The rules then decide as in policy version 1, and the decision is marked `degraded`. The same happens without account history, because the model was trained with it.

**Reasons from a fixed list.** SHAP values say which features raised the score. Each has one fixed sentence, shown only when it is also true for the payment.

**The registry.** MLflow records data hash, commit, settings, results and file in `data/mlflow`. It is a local SQLite file, so no server runs and nothing counts against the memory budget. MLflow sends usage data by default, and `just train` turns that off.

| State | Today |
|---|---|
| Candidate | The alias `candidate` in MLflow |
| Champion | The model that the policy in force names |
| Retired | A model that only older policies name. The file stays, so old decisions can be repeated |
| Shadow | Phase 8 |

## Rejected

- **A model server.** One more service that can fail, for a call that takes about a millisecond.
- **ONNX and the `shap` package.** Two more dependencies. XGBoost computes both itself.
- **Training on the GPU**, as the brief says. All 16 settings train in two minutes on the CPU, and a second run gives the same file, byte for byte. The GPU is for the graph network in Phase 5.
- **The model file outside git.** It is 1.2 MB. In git, a clone, the tests and the image all have the exact file.

## Consequences

- The API image needs NumPy, SciPy and XGBoost. We use the `xgboost-cpu` package, which is a tenth of the download.
- A new feature version needs a new model, and the API refuses the old one. Repeating decisions from before then needs the code of that time.
- Phase 3 compared the data with trees that had no regularisation, which made them look weak. That is corrected in the [data report](../data/simulator-report.md): 0.744 instead of 0.391 with late labels, and 0.799 instead of 0.591 with perfect ones.
