# Simulated data: report

Written by `just data`. Do not edit by hand. What the data is for and how it is made: [data sheet](simulator.md).

- Date and commit: 2026-12-29, `7f7a3d9`
- Seed 1, 8,000 people, 180 days, Python 3.13.18, Polars 2.2.0
- Checks: all passed

## Size and split

The split follows time. App transfers are the payments that get a risk score.

| Period | Payments | App transfers | Scam | Mule | Scams per 1,000 transfers |
| --- | ---: | ---: | ---: | ---: | ---: |
| train | 1,542,515 | 302,083 | 1,039 | 3,163 | 3.4 |
| validation | 442,424 | 99,024 | 350 | 1,227 | 3.5 |
| test | 472,800 | 106,887 | 365 | 1,682 | 3.4 |

## Attacks, and which are held out

Held-out attacks happen only in the test period, so no model can learn them.

| Kind | Attack | Train | Validation | Test | Stories | Held out |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| scam | business_email | 0 | 0 | 42 | 31 | yes |
| scam | e_commerce | 177 | 51 | 27 | 255 | no |
| scam | fake_official | 179 | 62 | 52 | 158 | no |
| scam | investment | 324 | 105 | 73 | 191 | no |
| scam | job | 359 | 132 | 66 | 138 | no |
| scam | loan | 0 | 0 | 105 | 45 | yes |
| mule | cycle | 0 | 0 | 202 | 6 | yes |
| mule | dormant_wakes_up | 154 | 67 | 10 | 23 | no |
| mule | fan_in_fan_out | 950 | 464 | 367 | 25 | no |
| mule | layered_chain | 641 | 392 | 307 | 25 | no |
| mule | mixed_use | 213 | 48 | 46 | 32 | no |
| mule | new_account_ring | 960 | 214 | 444 | 23 | no |
| mule | pass_through | 245 | 42 | 34 | 22 | no |
| mule | shared_device_ring | 0 | 0 | 272 | 5 | yes |

## Honest cases that look like attacks

The last two columns show how often the live policy would warn about or hold these payments, or only hold them. Payments that do not start in the app get no score.

| Case | Payments | In the app | Warned or held | Held |
| --- | ---: | ---: | ---: | ---: |
| account_wakes_up | 1,029 | 869 | 6.8% | 3.0% |
| daily_takings | 32,189 | 32,189 | 3.7% | 1.3% |
| house_deposit | 368 | 368 | 82.6% | 63.6% |
| night_emergency | 547 | 547 | 50.1% | 35.3% |
| online_seller | 152,223 | 152,223 | 5.5% | 1.8% |
| payroll | 38,856 | 0 | not scored | not scored |
| remittance_home | 5,182 | 5,182 | 3.9% | 1.6% |
| shared_rent | 6,597 | 6,597 | 7.6% | 2.2% |
| study_money_from_abroad | 5,690 | 0 | not scored | not scored |
| trip_fund | 7,051 | 7,051 | 11.8% | 3.8% |

## Distributions

![Amounts of scams and of honest payments to a new payee](amounts.png)

![Hours of scams and of honest payments to a new payee](hours.png)

App transfers by story. Amounts are in ringgit or Singapore dollars.

| Kind | Story | Transfers | Amount, 5% | Median | 95% | Median share of balance | On a call | First payment to payee |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| normal | account_wakes_up | 869 | 23 | 500 | 4,900 | 0.399 | 0.062 | 1.000 |
| normal | crypto_or_gift_card | 13,410 | 20 | 180 | 1,200 | 0.067 | 0.071 | 0.927 |
| normal | daily_takings | 32,189 | 18 | 316 | 4,830 | 0.649 | 0.029 | 0.017 |
| normal | family_and_friends | 205,718 | 10 | 63 | 356 | 0.028 | 0.037 | 0.394 |
| normal | festive_gifts | 17,100 | 10 | 40 | 106 | 0.016 | 0.031 | 0.274 |
| normal | house_deposit | 368 | 3,100 | 13,000 | 46,000 | 0.858 | 0.351 | 0.973 |
| normal | night_emergency | 547 | 10 | 800 | 12,500 | 0.536 | 0.644 | 0.726 |
| normal | online_seller | 152,223 | 10 | 50 | 230 | 0.021 | 0.069 | 0.952 |
| normal | remittance_home | 5,182 | 121 | 700 | 3,100 | 0.497 | 0.033 | 0.185 |
| normal | rent | 21,708 | 170 | 700 | 2,000 | 0.200 | 0.029 | 0.184 |
| normal | service_fee | 15,725 | 37 | 280 | 1,798 | 0.093 | 0.067 | 0.972 |
| normal | shared_rent | 6,597 | 170 | 510 | 2,250 | 0.169 | 0.035 | 0.239 |
| normal | supplier_invoice | 21,481 | 298 | 1,420 | 5,893 | 0.100 | 0.034 | 0.291 |
| normal | trip_fund | 7,051 | 100 | 340 | 2,037 | 0.104 | 0.055 | 0.994 |
| scam | business_email | 42 | 240 | 8,556 | 25,000 | 0.281 | 0.048 | 0.810 |
| scam | e_commerce | 255 | 39 | 199 | 645 | 0.109 | 0.078 | 1.000 |
| scam | fake_official | 293 | 34 | 800 | 12,500 | 0.661 | 0.713 | 0.638 |
| scam | investment | 502 | 46 | 1,000 | 4,249 | 0.715 | 0.102 | 0.540 |
| scam | job | 557 | 40 | 250 | 1,500 | 0.096 | 0.075 | 0.397 |
| scam | loan | 105 | 64 | 302 | 1,200 | 0.092 | 0.343 | 0.562 |

## Late and imperfect labels

![Share of scam payments reported by days since the payment](report-delay.png)

- Scam payments that are ever reported: 71.0%
- Median delay of those reports: 7.7 days
- Scam payments of the training period that the bank knows about when it ends: 601 of 1,039 (57.8%)
- Honest payments reported by mistake: 257
- Mule accounts the bank ever confirms: 344 of 737. Honest accounts confirmed by mistake: 7

## Leakage checks

How well one column alone separates scams from honest transfers, as ROC AUC. 0.5 is a coin toss. The check fails above 0.9, or above 0.552, which luck can reach, for the columns that carry no meaning.

| Column | AUC | Should mean something |
| --- | ---: | --- |
| `amount_minor` | 0.772 | yes |
| `share_of_balance` | 0.752 | yes |
| `amount_vs_usual` | 0.740 | yes |
| `pasted_account` | 0.650 | yes |
| `receiver_new_payers_24h` | 0.644 | yes |
| `seconds_on_screen` | 0.626 | yes |
| `received_count_7d` | 0.613 | yes |
| `sent_sum_7d` | 0.609 | yes |
| `receiver_round_share` | 0.608 | yes |
| `receiver_senders_24h` | 0.601 | yes |
| `payee_age_days` | 0.597 | yes |
| `received_count_24h` | 0.595 | yes |
| `receiver_passed_on_7d` | 0.583 | yes |
| `sent_count_7d` | 0.580 | yes |
| `active_call` | 0.578 | yes |
| `sent_sum_24h` | 0.577 | yes |
| `receiver_age_days` | 0.574 | yes |
| `hour` | 0.567 | yes |
| `sent_count_24h` | 0.562 | yes |
| `received_sum_7d` | 0.555 | yes |
| `limit_raised` | 0.552 | yes |
| `receiver_hold_minutes` | 0.545 | yes |
| `received_sum_24h` | 0.531 | yes |
| `receiver_idle_days` | 0.527 | yes |
| `name_mismatch` | 0.527 | yes |
| `remote_access` | 0.525 | yes |
| `hours_from_usual` | 0.520 | yes |
| `sent_sum_1h` | 0.515 | yes |
| `sent_count_5m` | 0.513 | yes |
| `sent_sum_5m` | 0.513 | yes |
| `first_payment_to_payee` | 0.512 | yes |
| `sent_count_1h` | 0.512 | yes |
| `received_count_1h` | 0.510 | yes |
| `receiver_digits` | 0.509 | no |
| `sender_digits` | 0.509 | no |
| `sender_age_days` | 0.509 | yes |
| `received_sum_1h` | 0.508 | yes |
| `received_sum_5m` | 0.503 | yes |
| `received_count_5m` | 0.503 | yes |
| `order_in_day` | 0.502 | no |
| `new_device` | 0.501 | yes |

## Simple baselines

Trained on the training period and scored on 105,205 transfers of the test period, 365 of them scams and 147 of those from held-out types. Payments that move stolen money on are left out here, because finding them is the mule task. Recall is the share of scams found when only 0.5% of transfers may raise an alert. The check fails when average precision is above 0.8.

| Baseline | Average precision | Recall, known scams | Recall, held-out scams |
| --- | ---: | ---: | ---: |
| Rules of the live policy | 0.109 | 33.0% | 23.1% |
| Logistic regression, late labels | 0.466 | 55.0% | 50.3% |
| Boosted trees, late labels | 0.744 | 78.9% | 69.4% |
| Boosted trees, perfect labels | 0.799 | 82.6% | 78.2% |

These exist to test the data. The product's model has its own [report](../models/scam-report.md).

Mule accounts: boosted trees on seven simple totals per account reach an average precision of 0.211 over 12,150 accounts of the test period, 220 of them active mules. This one trains on perfect labels.
