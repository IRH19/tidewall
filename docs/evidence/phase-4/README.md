# Phase 4 evidence

Hardware: Ryzen 7 7735HS, 16 GB RAM, Windows 11, Docker Desktop on WSL2 with a 9 GB limit. All runs on 2026-12-29.

## Gate: compared with rules only

Test period, 105,205 transfers with 365 scams. Command `just evaluate`, commit `6516675`, [full report](../../models/scam-report.md).

| | Rules only | Scam model |
|---|---:|---:|
| PR-AUC, with 95% range | 0.109 (0.081 to 0.146) | 0.751 (0.704 to 0.795) |
| Scams found when 0.5% of transfers raise an alert | 29.0% | 76.4% |
| Of these, held-out scam types | 23.1% | 74.1% |
| False alarms per scam found | 4.0 | 0.9 |
| Transfers interrupted at the thresholds in use | 3.9% | 1.4% |
| Scams interrupted | 60.8% | 88.5% |
| Scam money interrupted | 74.4% | 97.1% |
| Honest payments interrupted per scam | 17.4 | 3.7 |
| House deposits interrupted | 80.8% | 11.5% |
| Night emergencies interrupted | 53.2% | 34.2% |
| Old accounts that wake up, interrupted | 5.2% | 17.4% |

The last row got worse. The [model card](../../models/scam.md) lists the other weak points.

## Is it too good to be true?

The result is far above the trees of Phase 3, so it was checked for a leak before it was accepted.

| Check on the test period | PR-AUC |
|---|---:|
| Trained on shuffled labels | 0.004, the same as guessing |
| Best single feature | 0.100 |
| Trees of another library with the same regularisation | 0.745 |
| The same trees without it | 0.613 |

No payment is in both periods. The gap came from missing regularisation in the Phase 3 trees, and that is corrected. These four were one-off checks and are not a command in the repository. `tests/test_scam_model.py` repeats the main point on every run: in another simulated world, with customers the model has never seen, it must find more than twice the scams that the rules find.

## Promises and their tests

| Promise | Test |
|---|---|
| Minimum results, and limits per customer group | `test_minimum_results_on_unseen_customers`, `test_no_customer_group_is_treated_much_worse` |
| More risk never lowers the score | `test_more_risk_never_lowers_the_score` |
| Known payments keep their decision | `test_golden_decisions` |
| Stored decisions repeat, with the model | `test_live_features_equal_offline_ones_and_decisions_replay` |
| Missing or slow model: rules decide, marked degraded | `test_without_the_model_the_rules_decide_and_it_is_marked` |
| Broken or swapped file | `test_a_broken_file_does_not_stop_the_api`, `test_the_scorer_works_and_refuses_another_file` |
| One odd payment does not switch the model off | `test_one_odd_payment_does_not_switch_the_model_off` |
| Only reports that had arrived are used | `test_training_uses_only_reports_that_had_arrived` |
| The model alone never blocks | `test_the_model_alone_never_blocks` |

## Tried on the real stack

| Check | Result |
|---|---|
| Model file missing | API healthy. Risky payment held, ordinary one allowed, both marked degraded |
| Model file cut short | The same, and the log says which file cannot be used |
| Model back | Not degraded |
| Live world for 40 s | 206 payments, all scored by the model, at most 0.01 s behind |
| `just test`, `just lint`, `just scan` | 139 tests pass, no lint errors, no findings beyond the two dated exceptions |
| Browser tests | 5 of 5 pass |
| Memory with `just up full`, `just stats` | 2,928 MiB used, limits add up to 7,424 MiB. The API uses 93 MiB with `just up` |
| 300 payments, one after another, two runs | Median 7.7 and 7.6 ms, p95 9.8 and 10.1 ms, p99 26.6 and 25.1 ms. In Phase 3 the median was 6.8 ms. This is not a load test |
| `just train` twice | The same file, SHA-256 `22dc81db9db3` |

![Alerts page with decisions of the model and their reasons](alerts-desktop-light.png)

## What the checks caught

- The thresholds first came from a script outside the repository. `just train` now computes them, and gives the same two numbers.
- Any error paused the model for a second for everyone, so one odd payment could have switched it off. Now only slowness does.
- MLflow sends anonymous usage data by default. It was on during the first training runs and is now off.
