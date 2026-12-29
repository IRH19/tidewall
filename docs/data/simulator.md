# Data sheet: the simulated data

What the data is, how it is made and where it falls short. The measured numbers are in the generated [report](simulator-report.md).

## What it is for

It trains and tests the scam model and drives the live demo. It is separate from [AMLworld](amlworld.md), which is for finding mule accounts. The results of the two are never combined.

Do not use it to claim how well anything would work at a real bank.

## How to make it

```powershell
just data
```

This writes Parquet files to `data/simulated`, runs the leakage checks and rewrites the report. The folder is not in git. On one computer, the same seed, size and code always give the same data, and `manifest.json` records the seed, the commit and a hash of every file. Options go at the end, for example `just data --seed 7 --people 2000`. A run with other options also rewrites the report in `docs/data`.

## What is in it

Fictional people, businesses and banks in Malaysia and Singapore, over 180 days. Account numbers look like `FAKE-0123456789`. No real person, bank or account is behind any row, and no real data was used to set the amounts. They are our own estimates.

| Folder | Holds | Who may read it |
|---|---|---|
| `visible/` | Payments, accounts, customer reports and confirmed mule accounts | Features and models |
| `truth/` | What each payment really was, the mule rings, the customer groups | Evaluation only |

Times are UTC. Amounts are whole minor units with a currency code. Session fields, such as an active call or remote access, are simulated and empty for payments that do not start in the app.

## How it works

Each person, scam and ring is a small story in [app/sim](../../app/sim) that acts, waits and acts again. Stories share accounts and balances, so a payment only happens when the money is there.

- **Ordinary life:** salaries, rent, bills, shopping, family, small businesses, festive spikes, new phones, travel, and students and foreign workers sending or receiving money across borders.
- **Honest cases that look bad:** a house deposit, a shared trip, a flatmate who collects the rent, online sellers, payroll, an emergency at 3 a.m., and an old account that comes back into use.
- **Scams:** investment, fake official, job, online shopping, loan and business email.
- **Mule rings:** fan-in and fan-out, fast pass-through, chains, cycles, dormant accounts, new accounts, a shared phone, and mixed honest and criminal use.

## Labels

A bank learns about scams from its customers. So a report has a date, often weeks later, some victims never report, and some reports are wrong. A bank investigates the receiver of a report and may confirm a mule account, miss it, or wrong an honest customer.

Train only on reports that arrived before the training period ended. The baselines in the report do this.

## Held out

These attacks happen only in the test period, so results on them show how a model handles something new:

- Scams: `loan` and `business_email`
- Mule patterns: `cycle` and `shared_device_ring`

## Against circular success

A model can look good here by relearning our own rules. We work against that:

- Honest and criminal behaviour overlap in every field. Honest customers also take calls, paste account numbers and empty their accounts.
- Mules are drawn at random from all customer groups, so no group is a clue.
- The checks fail if one column alone separates scams, if a meaningless column predicts anything, or if a simple model is too good.
- The report publishes simple baselines, including the rules of the live policy. The [policy report](policy-report.md) has its thresholds and costs.

This lowers the risk. It does not remove it, because the same people wrote the attacks and the checks.

## Known limits

- Scams are far more common here than in real life, so that there are enough to learn from. Precision on this data says nothing about precision at a bank.
- Held-out groups are small. Report them with confidence intervals.
- Scammed money always goes to a mule account at a local bank first. Real scams also use cards, cash and foreign accounts.
- Balances grow for people who earn more than they spend, because nobody invests or saves elsewhere.
- Both festivals of 2026 fall in the training period.
- Every payment goes through. The world does not react to a warning or a hold.
- Customer groups are broad labels for fairness checks. They must never become features.

## Why not PaySim

[PaySim](https://www.kaggle.com/datasets/ealaxi/paysim1) is a popular alternative, but detected fraud is cancelled in it, so its balance columns give the answer away. Its own page says not to use them for fraud detection.
