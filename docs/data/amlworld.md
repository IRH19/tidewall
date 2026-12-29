# Data sheet: IBM AMLworld HI-Small

A public synthetic set of bank transactions with laundering labels, made by IBM. Tidewall uses it to find mule accounts. It is separate from [our own simulator](simulator.md), and the results are never combined.

Measured on 2026-12-29: 5,078,345 transactions, 5,177 of them laundering (0.102%). The [report](amlworld-report.md) has the label balance per day and both splits.

## Source and licence

| | |
|---|---|
| Source | [Kaggle, IBM Transactions for Anti Money Laundering](https://www.kaggle.com/datasets/ealtman2019/ibm-transactions-for-anti-money-laundering-aml), version 8, file `HI-Small_Trans.csv`, 475,664,283 bytes |
| Paper | Altman et al., [Realistic Synthetic Financial Transactions for Anti-Money Laundering Models](https://arxiv.org/abs/2306.16424) |
| Licence | [Community Data License Agreement, Sharing, version 1.0](https://cdla.dev/sharing-1-0/) |

What the licence means for this project, read on 2026-12-29. This is our reading and not legal advice.

- We may use the data, also commercially (sections 2.1 and 3.3).
- Whoever publishes the data, or a changed copy, must use the same licence, keep the credits and mark changed files (section 3.1). We publish neither, so the data stays out of git.
- Results, such as scores and trained models, carry no conditions if they contain no more than a tiny part of the data (sections 1.11 and 3.5).

## Get it

You need your own Kaggle account. The download is about 476 MB unpacked.

```powershell
uv tool run --from kaggle==2.2.6 kaggle auth login
```

```powershell
just amlworld
```

The first command opens Kaggle in your browser. Tidewall never sees your password or token.

## What the publisher says

The Kaggle page lists about 5 million transactions and 515,000 accounts from 1 to 10 September 2022, with 1 laundering transaction in 981. It also says that some transactions come after that period, and that all of those are laundering.

## What we measured instead

There is a tail of 1,108 rows from 11 to 18 September, but it is **not all laundering**: 655 rows are, or 59%. An ordinary day has between 0.03% and 0.21%.

Those few rows matter. They are 0.1% of the paper's test period and hold 36% of its laundering rows (655 of 1,798).

## The tail, and two splits

A random split would mix past and future. A split by time that keeps the tail would put many easy laundering rows at the end of the test period, where the date alone gives them away. So we report two results (see [ADR 0005](../adr/0005-changes-to-the-brief.md)):

1. **Headline:** the tail is removed, then 60/20/20 by time. Days at the end with less than 1% of a usual day's rows count as tail.
2. **For comparison:** 60/20/20 by time with the tail, as in the paper.

## The number to compare with

F1 score for the laundering class on HI-Small, from Table 2 of version 3 of the paper, in percent:

| Model in the paper | F1 |
|---|---|
| Graph features with XGBoost | 63.23 ± 0.17 |
| Graph features with LightGBM | 62.86 ± 0.25 |
| PNA, a graph neural network | 56.77 ± 2.41 |
| GIN with edge updates | 47.73 ± 7.86 |
| GIN | 28.70 ± 1.13 |

Only the second split may be compared with these.
