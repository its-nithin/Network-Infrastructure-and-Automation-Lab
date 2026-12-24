# Failover results

Measured on 2026-12-24: 10 runs of each fault on each branch, one at a time. All 40 runs passed. The time of every run is in [failover-times.csv](failover-times.csv).

Times are in seconds: the median, then the fastest and slowest run.

| Branch | Fault | Passed | Failover to HQ | Failover to the internet | Recovery | Longest gap in recovery |
|---|---|---|---|---|---|---|
| b1 | link-down | 10 of 10 | 0.04 (0.02 to 0.08) | 1.03 (1.02 to 1.04) | 2.29 (2.18 to 2.49) | 0.02 |
| b1 | silent-drop | 10 of 10 | 3.85 (3.08 to 3.97) | 4.86 (4.09 to 4.98) | 2.95 (1.92 to 3.15) | 0.02 |
| b2 | link-down | 10 of 10 | 0.03 (0.02 to 0.09) | 1.03 (1.02 to 1.04) | 2.27 (1.52 to 2.36) | 0.02 |
| b2 | silent-drop | 10 of 10 | 3.87 (3.04 to 4.02) | 4.88 (3.64 to 5.03) | 2.99 (1.15 to 3.18) | 0.02 |

The limits are 5 seconds for a cut link and 10 seconds for a silent drop, and the slower of the two destinations has to meet them.

## What the times mean

- **Failover** is the longest time a branch staff PC went without an answer after the fault. It pings an HQ server and the simulated internet 100 times a second.
- **Recovery** is the time from the repair until every neighbor and route is back to normal. Traffic keeps using the backup link meanwhile: no gap was longer than 0.02 seconds.

## What they show

- **A cut link is noticed at once.** Both routers lose the signal and switch immediately.
- **A silent drop takes 3 to 4 seconds to notice**, because only OSPF's dead timer can detect it. The timer is 4 seconds and restarts with each hello, once a second, so the wait depends on when the fault starts.
- **Internet traffic usually comes back about 1 second after traffic to HQ.** The kernel's log shows the default route moving about a second after the routes to other sites. The cause in FRR has not been investigated.

## Limits

- This is a container lab on one PC. The links have no real distance or load, so real networks will differ.
- The timers are set low for a lab. OSPF's usual defaults, a 10-second hello and a 40-second dead timer, would make a silent drop take far longer to notice.
- Failover times matched the kernel's route log to within 0.05 seconds in three separate runs. Recovery is overstated by about 0.2 to 0.3 seconds, because it is checked by polling.
- A later single run, just after a fresh deploy, took 8.02 seconds to recover on Branch 2 after a silent drop. Traffic was not interrupted (longest gap 0.02 seconds). The cause has not been investigated, so expect an occasional slow recovery.

## Repeat it

In an Ubuntu terminal, with the lab deployed. This takes about 5 minutes:

```bash
bash scripts/lab.sh measure --runs 10 --csv docs/failover-times.csv
```
