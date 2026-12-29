# Phase 2 evidence

Hardware: Ryzen 7 7735HS, 16 GB RAM, Windows 11, Docker Desktop on WSL2 with a 9 GB limit. All runs on 2026-12-29.

## Gate

| Check | Result | How |
|---|---|---|
| Data report with distributions | Pass, see the [report](../../data/simulator-report.md) | `just data` |
| Hard negatives | Pass, ten kinds, each counted in the report | `just data` |
| Held-out attack types | Pass, two scam types and two mule patterns, only in the test period | `just data`, `just test` |
| Late and imperfect labels | Pass, delays and mistakes measured in the report | `just data` |
| Leakage checks | Pass for seed 1, and for seeds 11 and 12 with 2,500 people | `just data` |
| AMLworld label balance | Measured, see the [report](../../data/amlworld-report.md). Recounted with separate `awk` code, same totals for every day, the tail and the headline split | `just amlworld` |

## Tried by hand

| Check | Result |
|---|---|
| The full data set built twice from one commit (`e6e4035`) | All seven files identical by SHA-256 |
| Time for `just data` | 77 s, one run, with a second build running beside it |
| Live world for 75 s at 7,200 times real time, full stack | 984 payments sent, at most 0.4 s behind. 60 warned or held |
| Alerts after that run and four sample payments | 64 warned or held decisions, 64 alerts, none twice |
| Live world for 200 s, past a token renewal | 1,513 payments sent, at most 0.6 s behind, no error |
| Browser tests after both live runs | 5 of 5 pass |

## What the checks caught

These were bugs in the simulator or its checks, found and fixed in this phase:

- Some people paid themselves, and some accounts were used before they were open.
- Some salaries were paid twice in the first month, and late joiners sent festive gifts months late.
- Scams jumped at 07:00, because of how waiting overnight was simulated. The hour alone separated scams with an AUC of 0.63, and 0.57 after the fix.
- A browser test counted table rows and failed once more than 50 alerts existed.

The fixed rules of Phase 1 find 9.2% of the known scam types in the test period when 0.5% of transfers may raise an alert. Later phases must beat that.
