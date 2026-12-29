# Scam model: evaluation

Written by `just evaluate`. Do not edit by hand. What the model is for, and what these results mean: [model card](scam.md).

- Date and commit: 2026-12-29, `6516675`
- Model `app/scam_models/1.json`, SHA-256 `22dc81db9db3`, trained on this data set. Settings: tree_method hist, max_depth 8, min_child_weight 5, n_estimators 300
- Test period: 105,205 transfers, 365 of them scams (0.35%), 147 of those from held-out types. Payments that move stolen money on are left out, because finding them is the mule task.
- Simulated data only. This does not show how the model would do at a real bank.

## Compared with the rules

PR-AUC is the area under the precision-recall curve. Its range is a 95% bootstrap interval over 500 draws of customers. The other columns are for the 0.5% of transfers with the highest score.

|  | PR-AUC | 95% range | Scams found | Known types | Held-out types | Scam money | False alarms per scam |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Rules only | 0.109 | 0.081 to 0.146 | 29.0% | 33.0% | 23.1% | 42.2% | 4.0 |
| Logistic regression | 0.468 | 0.402 to 0.532 | 55.6% | 57.8% | 52.4% | 80.3% | 1.6 |
| Scam model | 0.751 | 0.704 to 0.795 | 76.4% | 78.0% | 74.1% | 87.3% | 0.9 |
| Scam model, without session features | 0.733 | 0.682 to 0.781 | 75.1% | 75.2% | 74.8% | 93.5% | 0.9 |
| Scam model, without account history | 0.189 | 0.142 to 0.246 | 34.2% | 39.9% | 25.9% | 40.9% | 3.2 |

![Precision and recall of the model and the rules](scam-precision-recall.png)

Graph features arrive in Phase 5, so there is no result without them yet.

## Decisions at the thresholds in use

Policy version 2 warns from a probability of 1.0% and holds from 1.5%. The rules warn from 60 points and hold from 80.

|  | Transfers interrupted | Held | Scams interrupted | Scams held | Scam money interrupted | Honest payments interrupted per scam |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Rules only | 3.9% | 1.3% | 60.8% | 43.6% | 74.4% | 17.4 |
| Scam model | 1.4% | 0.9% | 88.5% | 84.9% | 97.1% | 3.7 |

Cost in ringgit, with the planning assumptions in `config/costs.toml`:

|  | Total | Lost to scams | Friction | Analysts |
| --- | ---: | ---: | ---: | ---: |
| No interruptions | 1,026,866 | 1,026,866 | 0 | 0 |
| Rules only | 575,800 | 544,236 | 22,777 | 8,787 |
| Scam model | 248,664 | 231,672 | 10,665 | 6,327 |

## Scam types

Share of transfers warned or held.

| Scam | Held out | Transfers | Rules only | Scam model |
| --- | --- | ---: | ---: | ---: |
| e_commerce | no | 27 | 25.9% | 66.7% |
| fake_official | no | 52 | 86.5% | 96.2% |
| investment | no | 73 | 72.6% | 97.3% |
| job | no | 66 | 53.0% | 84.8% |
| business_email | yes | 42 | 69.0% | 97.6% |
| loan | yes | 105 | 50.5% | 82.9% |

## Honest cases that look like scams

Share of transfers warned or held. Lower is better.

| Case | Transfers | Rules only | Scam model |
| --- | ---: | ---: | ---: |
| account_wakes_up | 172 | 5.2% | 17.4% |
| daily_takings | 6,685 | 3.6% | 0.0% |
| house_deposit | 78 | 80.8% | 11.5% |
| night_emergency | 111 | 53.2% | 34.2% |
| online_seller | 32,488 | 5.7% | 0.8% |
| remittance_home | 1,492 | 3.4% | 0.0% |
| shared_rent | 1,397 | 6.6% | 1.6% |
| trip_fund | 1,496 | 14.6% | 10.0% |

## Calibration

The model learns from reports, and many victims never report or report late. If it were perfectly calibrated, it would match the reports and stay below the truth.

| Predicted | Transfers | Mean prediction | Reported by the end | Really scams |
| ---: | ---: | ---: | ---: | ---: |
| 0.0% to 0.5% | 101,973 | 0.1% | 0.0% | 0.0% |
| 0.5% to 1.0% | 1,730 | 0.7% | 0.5% | 0.7% |
| 1.0% to 3.0% | 993 | 1.6% | 2.8% | 4.8% |
| 3.0% to 10.0% | 288 | 5.0% | 13.5% | 26.7% |
| 10.0% to 30.0% | 133 | 17.9% | 42.1% | 82.7% |
| 30.0% to 60.0% | 61 | 42.4% | 55.7% | 100.0% |
| 60.0% to 100.0% | 27 | 72.7% | 74.1% | 100.0% |

![Predicted probability against what happened](scam-reliability.png)

## Slices

Scams and honest transfers that the model interrupts, by group. Customer groups are used for this check only and are never a feature.

| Slice | Group | Transfers | Scams | Scams interrupted | Honest interrupted |
| --- | --- | ---: | ---: | ---: | ---: |
| Amount, RM | below 100 | 49,104 | 38 | 78.9% | 0.4% |
| Amount, RM | 100 to 1,000 | 44,537 | 182 | 84.1% | 2.0% |
| Amount, RM | 1,000 to 5,000 | 10,295 | 88 | 97.7% | 1.1% |
| Amount, RM | 5,000 and more | 1,269 | 57 | 94.7% | 2.3% |
| Age of the receiving account | below 30 days | 1,050 | 51 | 98.0% | 10.4% |
| Age of the receiving account | 30 to 90 days | 2,281 | 17 | 88.2% | 4.1% |
| Age of the receiving account | 90 to 365 days | 8,102 | 23 | 82.6% | 1.1% |
| Age of the receiving account | a year and more | 93,772 | 274 | 87.2% | 1.0% |
| Age of the customer's account | below 90 days | 4,522 | 11 | 72.7% | 1.2% |
| Age of the customer's account | 90 to 365 days | 8,958 | 13 | 92.3% | 1.1% |
| Age of the customer's account | a year and more | 91,725 | 341 | 88.9% | 1.2% |
| Customer group | foreign_worker | 9,130 | 18 | 88.9% | 1.7% |
| Customer group | person | 172 | 0 | no scams | 17.4% |
| Customer group | retiree | 8,304 | 26 | 100.0% | 1.2% |
| Customer group | salaried | 53,329 | 167 | 85.0% | 1.2% |
| Customer group | self_employed | 23,670 | 111 | 89.2% | 0.5% |
| Customer group | student | 10,600 | 43 | 93.0% | 1.5% |

## Twenty worst mistakes

The ten largest of 42 missed scams, and the ten honest transfers with the highest probability. The last column names the features that pushed hardest in the wrong direction.

| Mistake | Story | RM | Probability | Misled by |
| --- | --- | ---: | ---: | --- |
| Missed scam | `investment` | 6,000 | 0.4% | `receiver_hold_minutes`, `receiver_passed_on_7d`, `pasted_account` |
| Missed scam | `investment` | 6,000 | 0.3% | `receiver_hold_minutes`, `pasted_account`, `seconds_on_screen` |
| Missed scam | `business_email` | 5,500 | 0.4% | `receiver_hold_minutes`, `seconds_on_screen`, `pasted_account` |
| Missed scam | `job` | 1,564 | 0.4% | `receiver_round_share`, `received_count_7d`, `hour` |
| Missed scam | `loan` | 1,289 | 0.4% | `received_count_7d`, `receiver_round_share`, `receiver_new_payers_24h` |
| Missed scam | `loan` | 880 | 0.2% | `payee_age_days`, `share_of_balance`, `pasted_account` |
| Missed scam | `e_commerce` | 480 | 0.9% | `share_of_balance`, `hour`, `pasted_account` |
| Missed scam | `e_commerce` | 480 | 0.3% | `receiver_hold_minutes`, `share_of_balance`, `hour` |
| Missed scam | `loan` | 460 | 0.8% | `receiver_hold_minutes`, `share_of_balance`, `receiver_idle_days` |
| Missed scam | `e_commerce` | 448 | 0.4% | `receiver_hold_minutes`, `pasted_account`, `sender_age_days` |
| Honest, stopped | `trip_fund` | 1,920 | 21.6% | `share_of_balance`, `limit_raised`, `seconds_on_screen` |
| Honest, stopped | `online_seller` | 81 | 18.3% | `share_of_balance`, `active_call`, `name_mismatch` |
| Honest, stopped | `family_and_friends` | 100 | 16.8% | `share_of_balance`, `receiver_hold_minutes`, `seconds_on_screen` |
| Honest, stopped | `family_and_friends` | 147 | 16.7% | `share_of_balance`, `receiver_hold_minutes`, `receiver_round_share` |
| Honest, stopped | `night_emergency` | 10,500 | 16.5% | `share_of_balance`, `active_call`, `amount_minor` |
| Honest, stopped | `family_and_friends` | 110 | 16.3% | `share_of_balance`, `active_call`, `seconds_on_screen` |
| Honest, stopped | `family_and_friends` | 180 | 15.7% | `payee_age_days`, `receiver_hold_minutes`, `share_of_balance` |
| Honest, stopped | `online_seller` | 396 | 15.2% | `share_of_balance`, `receiver_hold_minutes`, `pasted_account` |
| Honest, stopped | `family_and_friends` | 1,763 | 15.2% | `share_of_balance`, `amount_minor`, `amount_vs_usual` |
| Honest, stopped | `online_seller` | 213 | 15.2% | `receiver_hold_minutes`, `share_of_balance`, `active_call` |
