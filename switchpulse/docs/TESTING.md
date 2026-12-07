# SwitchPulse testing

Two kinds of testing:

1. **Automated tests** (`python -m pytest`): run anywhere, on **simulated data**. They prove the logic: queries, thresholds, no-data handling, deployment, tools.
2. **Live scenario tests** on the sandbox: prove detection on real Mojaloop traffic. Record only actual results and evidence in the tables.

Rules for live tests: only the approved sandbox and test parties; load at most 2 transfers/s unless the facilitators approve more; faults only on your own DFSPs; never present simulated data as sandbox measurements.

## 1. Automated tests — results

Latest local run in this workspace: **52 passed, 0 failed** (`python -m pytest -q`).

| Area | What is verified |
|---|---|
| SQL logic | failure % = failed / finished; duplicate state rows counted once; in-flight and old transfers excluded; no traffic gives NULL (not 0 %); minimum-volume gate; corridor breakdown names payer and payee; error codes found via `transferId`; affected-transfer filter incl. "All"; durations and slow counts per corridor; Grafana time filter and per-minute buckets |
| Generation | every dashboard/rule PromQL expression parses; every SQL statement parses as MySQL; panel IDs unique, no overlapping panels; every alert links to an existing panel; thresholds follow the baseline; blind rules alert on no data, the others do not; NaN dropped; team id makes UIDs unique; no secrets in contact-point config; config/profile validation |
| Challenge 3 | every component and flow query parses; unique component-flow mapping labels; expected=false exclusion; spec>0 gating; NO DATA handling; worst-state flow aggregation; component/runbook alert labels; Istio ratio guards; one runbook section per configured component |
| Commands vs mock Grafana | `check` passes, flags a wrong metric prefix with the right suggestion, a wrong data-source UID and a bad token; `baseline` measures and saves, refuses thin, blind or saturated windows; `deploy` targets existing folders, respects contact-point mode, creates the dashboard and rules, sends `X-Disable-Provenance`, never touches notification policies, is repeatable, and writes manual fallback files on API refusal; `incident` lists affected transfers and error codes |
| Tools | SDK/Pivotal load-generation and delay-proxy behaviors, including RS256 signing, request ordering, error logging, direction swap and rate bounds |

**Limits of the automated tests:** the MySQL queries run on SQLite after automatic translation (the logic is tested, MySQL itself is not). PromQL is checked for syntax only; Challenge 3 expressions still need live Grafana query/render verification. Grafana is a mock implementing the API calls SwitchPulse uses. Grafana 11 rendering was not tested by the automated suite.

## 2. Live preparation (once)

| Step | Command | Pass when |
|---|---|---|
| P1 | `python switchpulse.py --profile sandbox check` | "All checks passed" |
| P2 | `python switchpulse.py --profile sandbox deploy` | dashboard opens, panels show data or NO DATA (no errors) |
| P3 | `python tools/loadgen.py --phase smoke --minutes 0.1` | transfers completed; they appear in "Completed transfers" |
| P3a | `python tools/loadgen.py --mode pivotal --phase pivotal-smoke --once --amount 1` | one signed Pivotal transfer reaches `COMPLETED` |
| P3b | `python tools/loadgen.py --mode pivotal --phase pivotal-load --minutes 2 --rate 0.5 --amount 1` | 60 transfers are logged; compare completions/failures and check Prometheus prepare counts |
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

## 8. Test E — service unavailable (facilitator approval required)

**Not run.** SwitchPulse must not scale, stop or delete any shared sandbox service.
Request an agreed window and have facilitators perform the change and recovery.

Suggested request:

> We would like to validate SwitchPulse Challenge 3 in the shared sandbox. At a
> time you approve, could a facilitator temporarily scale either
> `moja-transaction-requests-service` or `moja-quoting-service-handler` in the
> `mojaloop` namespace from 1 replica to 0 for 2 minutes, then restore it to 1?
> Please choose the lower-impact service and confirm the exact start/end times.
> We will observe only the Team 2 dashboard and alert state; we will not change
> any service ourselves. Expected result: the Agreement tile becomes DOWN, the
> component alert names the service and Agreement flow with a runbook link, and
> the alert resolves after recovery. If this is not permitted, we will not inject
> the fault and will demonstrate only the latency-source path using our controlled
> DFSP after separate approval.

Record the facilitator, approval, UTC timestamps, observed tile/rule state, resolved
time and screenshots in `evidence/`. The service-to-flow relationships are
configuration proposals; keep any unconfirmed mapping marked as assumed. No simulated
data is presented as a live outage result.
