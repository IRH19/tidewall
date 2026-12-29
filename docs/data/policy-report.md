# Decision policy: report

Written by `just data`. Do not edit by hand. The policy is `migrations/policies/1.json`, and the costs are planning assumptions in `config/costs.toml`, not measurements.

- Date and commit: 2026-12-29, `253b7b1`
- Cheapest thresholds on the training period: warn from 60, hold from 80. In use: 60 and 80

## Rules

On 302,083 transfers of the training period. A scam here is one that a customer had reported by the end of the validation period: 840. The fitted weight is a logistic regression coefficient times 20. The points in use are rounded by hand from an earlier fit.

| Reason | Conditions | Points | Applies to | Of those, scams | Fitted |
| --- | --- | ---: | ---: | ---: | ---: |
| REMOTE_ACCESS | `remote_access` eq True | 30 | 1,888 | 2.6% | 15 |
| REMOTE_ACCESS | `remote_access` eq True and `active_call` eq True | at least HOLD | 126 | 17.5% | hard rule |
| ACTIVE_CALL | `active_call` eq True | 25 | 14,722 | 1.1% | 27 |
| LIMIT_RAISED | `limit_raised` eq True | 30 | 6,389 | 1.5% | 21 |
| MOST_OF_BALANCE | `share_of_balance` gte 0.5 | 30 | 33,061 | 0.9% | 33 |
| UNUSUAL_AMOUNT | `amount_vs_usual` gte 5 | 25 | 41,437 | 0.7% | 26 |
| PASTED_ACCOUNT | `pasted_account` eq True | 20 | 74,008 | 0.6% | 19 |
| NAME_MISMATCH | `name_mismatch` eq True | 15 | 16,277 | 0.5% | 7 |
| NEW_ACCOUNT | `receiver_age_days` lte 90 | 25 | 8,890 | 1.2% | 23 |
| MONEY_MOVES_ON | `receiver_hold_minutes` lte 360 | 35 | 24,673 | 1.4% | 45 |

## Costs on the training period

This is what the thresholds were chosen on. The two shifted rows show the trade-off.

| Thresholds | Warn, hold from | Total cost, RM | Lost to scams | Friction | Analysts | Payments warned | Held | Scams warned or held | Scams held |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| No interruptions | none | 979,140 | 979,140 | 0 | 0 | 0.0% | 0.0% | 0.0% | 0.0% |
| In use | 60, 80 | 578,718 | 488,779 | 65,932 | 24,007 | 2.7% | 1.2% | 45.2% | 32.7% |
| 20 points stricter | 40, 60 | 695,516 | 381,719 | 235,617 | 78,180 | 10.9% | 3.9% | 63.7% | 45.2% |
| 20 points looser | 80, 100 | 632,158 | 611,761 | 15,050 | 5,347 | 0.9% | 0.3% | 32.7% | 18.6% |

## Costs on the test period

105,205 transfers that nothing was chosen on, with the true answers: 365 scams. More scams are visible here than a bank would know about.

| Thresholds | Warn, hold from | Total cost, RM | Lost to scams | Friction | Analysts | Payments warned | Held | Scams warned or held | Scams held |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| No interruptions | none | 1,026,866 | 1,026,866 | 0 | 0 | 0.0% | 0.0% | 0.0% | 0.0% |
| In use | 60, 80 | 575,800 | 544,236 | 22,777 | 8,787 | 2.6% | 1.3% | 60.8% | 43.0% |
| 20 points stricter | 40, 60 | 472,941 | 364,550 | 81,298 | 27,093 | 11.3% | 3.9% | 82.2% | 60.8% |
| 20 points looser | 80, 100 | 702,830 | 696,003 | 4,987 | 1,840 | 1.0% | 0.3% | 43.0% | 19.5% |

![Scams interrupted, by how many payments are interrupted](policy-trade-off.png)
