# Phase 1 evidence

Hardware: Ryzen 7 7735HS, 16 GB RAM, Windows 11, Docker Desktop on WSL2 with a 9 GB limit. All runs on 2026-12-29.

## Gate

| Check | Result | How |
|---|---|---|
| End to end: a payment becomes a live row, as one trace | Pass | `just e2e` |
| Sign-in, sign-out, and refusal without the role | Pass | `just e2e` |
| One trace over simulator, API, relay, worker and push | [trace.png](trace.png), 9 spans | `just seed` with the alerts page open |
| Memory of the full stack | Pass, see [full-stack.txt](full-stack.txt) | `just stats`, no load |

## Failures tried by hand

One run each unless noted, so these show behaviour and are not benchmarks. The delay is from scoring to the stored alert.

| Failure | Result |
|---|---|
| None | 0.04 to 0.23 s, 5 payments |
| Worker restarted | 1.7 s |
| Worker killed | 6.3 s |
| Redpanda stopped, payment sent, Redpanda started | 5.0 s. The payment was still scored |
| PostgreSQL restarted | API answered 503, then recovered. Every accepted payment had an alert |
| API stopped with the page open | The page said it was not live, and was live again 2.9 to 4.9 s after the API returned (3 runs), without a reload |
| Access token expired with the page open | Renewed unnoticed, next alert arrived live |
| Session ended in Keycloak | The page said so within one token lifetime |

## Screens

Checked at 390, 768, 1440 and 1920 pixels in both themes, with no sideways scrolling. axe found no WCAG 2.2 AA violations on the alerts and sign-in pages. An automated check cannot prove full conformance.

![Alerts on a desktop](alerts-desktop-dark.png)
![Alerts on a phone](alerts-phone-light.png)
![Live updates interrupted](not-live.png)
