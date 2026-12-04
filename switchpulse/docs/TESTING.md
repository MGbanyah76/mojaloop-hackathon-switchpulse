# SwitchPulse testing

Two kinds of testing:

1. **Automated tests** (`python -m pytest`): run anywhere, on **simulated data**. They prove the logic: queries, thresholds, no-data handling, deployment, tools.
2. **Live scenario tests** on the sandbox (Test A and Test B below): prove detection on real Mojaloop traffic. Record the actual results and evidence in the tables.

Rules for live tests: only the approved sandbox and test parties; load at most 2 transfers/s unless the facilitators approve more; faults only on your own DFSPs; never present simulated data as sandbox measurements.

## 1. Automated tests — results

Run on 4 December 2026, Python 3.12, in the development workspace: **30 passed, 0 failed**.

| Area | What is verified |
|---|---|
| SQL logic (10 tests) | failure % = failed / finished; duplicate state rows counted once; in-flight and old transfers excluded; no traffic gives NULL (not 0 %); minimum-volume gate; corridor breakdown names payer and payee; error codes found via `transferId` (and the old join shown to fail); affected-transfer filter incl. "All"; durations and slow counts per corridor; Grafana time filter and per-minute buckets |
| Generation (8 tests) | every PromQL expression parses; every SQL statement parses as MySQL; panel IDs unique, no overlapping panels; every alert links to an existing panel; thresholds follow the baseline (1 % → 6 %, 0.4 s → 0.8 s); blind rules alert on no data, the others do not; NaN dropped; team id makes all UIDs unique; contact point holds no secret; config validation; profile overlay |
| Commands vs mock Grafana (8 tests) | `check` passes, flags a wrong metric prefix with the right suggestion, a wrong data-source UID and a bad token; `baseline` measures and saves, refuses thin, blind or saturated windows; `deploy` creates the folder, contact point (secret from the environment), dashboard and rules, sends `X-Disable-Provenance`, never touches notification policies, is repeatable, adds and removes rules as the baseline changes, refuses without UIDs or secret; `incident` lists affected transfers and error codes |
| Tools (4 tests) | load generator continues through party and quote acceptance, injects the failure amount at the requested fraction, logs a CSV, enforces the rate cap; delay proxy forwards body and headers, needs the token, bounds the delay, delays only matching paths, recovers at 0 ms, reports an unreachable backend |

**Limits of the automated tests:** the MySQL queries run on SQLite after automatic translation (the logic is tested, MySQL itself is not). PromQL is checked for syntax only; its results are verified in the live tests. Grafana is a mock implementing the API calls SwitchPulse uses. Grafana 11 rendering of the dashboard was not tested here.

## 2. Live preparation (once)

| Step | Command | Pass when |
|---|---|---|
| P1 | `python switchpulse.py --profile sandbox check` | "All checks passed" |
| P2 | `python switchpulse.py --profile sandbox deploy` | dashboard opens, panels show data or NO DATA (no errors) |
| P3 | `python tools/loadgen.py --phase smoke --minutes 0.1` | transfers completed; they appear in "Completed transfers" |
| P4 | Confirm with the facilitators that the payee simulator loads the example rule (amount 123 → error 4001) | one transfer of 123 fails with 4001 |
| P5 | `python tools/loadgen.py --phase baseline --minutes 20`, then `python switchpulse.py --profile sandbox baseline`, then `deploy` | baseline saved; header shows it; no alert fired during the 20 minutes |

## 3. Test A — increasing transaction failure rate

| Step | Action | Expected |
|---|---|---|
| A1 | `loadgen.py --phase normal-A --minutes 5` | failure % near baseline, no alert |
| A2 | `loadgen.py --phase fault-A --minutes 5 --failure-fraction 0.3` | failed bars appear; failure % rises toward 30 % |
| A3 | wait | within ~1.5 min of crossing: **"transfer failure rate above threshold"** and **"failing payment corridor"** fire; webhook receives them naming payer and payee |
| A4 | `switchpulse.py --profile sandbox incident --minutes 10 --out evidence/incident-A.md` | lists the failed transfer IDs, error 4001 |
| A5 | `loadgen.py --phase recovery-A --minutes 6` | failure % falls back; after the 5-min window clears, RESOLVED notifications |
| A6 | repeat A1–A5 without code changes | same result |

## 4. Test B — increasing transaction latency

Needs the delay proxy in front of **your own** payee backend (e.g. set the payee SDK's backend endpoint to the proxy). Agree this with the facilitators.

| Step | Action | Expected |
|---|---|---|
| B0 | `python tools/delay_proxy.py --listen 0.0.0.0:4100 --target <payee backend>`; repoint the payee SDK backend to it | traffic unchanged at 0 ms |
| B1 | `loadgen.py --phase normal-B --minutes 5` | p95 near baseline, no alert |
| B2 | `curl -X POST -H "X-Control-Token: $DELAY_PROXY_TOKEN" "http://<proxy>:4100/__switchpulse/delay?ms=1500"`, keep load running | p95 rises above the alert line; the transfer phase line climbs in "Slowdown by phase"; the payee rises in "DFSP response time" if callbacks are delayed |
| B3 | wait | **"transfer latency above threshold"** fires, plus the phase alert naming the slow phase |
| B4 | set `ms=0` | p95 returns to baseline; RESOLVED notifications |
| B5 | repeat B1–B4 | same result |

Keep the delay well below the transfer expiry (default 60 s) and below 5 s, the top histogram bucket. Larger delays read as ≈5 s.

## 5. Results (fill in during the live run)

| Test | Date / time (UTC) | Detected? | Time from fault to alert | Alert named | Resolved? | Evidence file |
|---|---|---|---|---|---|---|
| P5 baseline | | | n/a | | n/a | config/baseline.yaml |
| A run 1 | | | | | | |
| A run 2 | | | | | | |
| B run 1 | | | | | | |
| B run 2 | | | | | | |

Evidence to save in `evidence/`: the load CSV (`load-log.csv`, client-side view), screenshots of the dashboard at baseline, at detection and after recovery, the webhook payloads (firing and resolved), and `incident-A.md`.

## 6. Test C — participant liquidity (live, approval required)

Not run until the facilitators provide written approval for the fault/load procedure and identify the team's controlled payer DFSP.

Expected evidence: warning and critical alerts precede the first `4001`/`4200` final rejection, the ledger timestamp proves the ordering, alerts name participant/currency/binding limit/headroom, and resolved alerts appear after recovery.

## 7. Test D — participant stops responding (live, approval required)

Not run until the facilitators identify the team's controlled payee DFSP and approve one of the controlled fault methods.

Expected evidence: the not-responding alert names the DFSP, lists affected transfer IDs, and resolves after the payee recovers. `python switchpulse.py incident --participant <DFSP>` must reproduce the affected scope.
