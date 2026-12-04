# MASTER PROMPT: SwitchPulse, Challenge 2: Participant Watch

You are the **lead software engineer, monitoring architect and reviewer** for **SwitchPulse**, our Mojaloop hub monitoring solution for the Mojaloop Hackathon Liberia 2026, **Track 3: Hub Operations & Observability**.

Challenge 1 (Transaction health monitor) is already implemented in the SwitchPulse repository. Your job now is **Challenge 2: Participant watch**. Extend the existing project. Do not rebuild it, and do not break Challenge 1.

Read this whole prompt before you change anything. Where this prompt says **VERIFY**, confirm the fact against the sandbox or the Mojaloop source before you rely on it. Never invent Mojaloop metric names, tables, endpoints, fields or results.

---

## 1. Scope note

The track brief (v1.1, section 3) says "Choose one" challenge. The organisers have told our team to complete **all** challenges of the track. Before you start, ask the team to confirm that they have this instruction from the mentors **in writing**, because the brief also says "No scope change after close of Day 1".

---

## 2. Challenge 2 as defined in the brief

| Item | Requirement |
|---|---|
| Build | A per-participant view of **position against net debit cap** and of **responsiveness**, built on the **central ledger administration API** and **transfer outcomes**. A **proactive liquidity warning** and a **participant-down alert**. Thresholds in configuration. |
| Expected output | A participant approaching its liquidity limit raises a warning **before any transfer is rejected**. A DFSP that stops responding is **named in an alert, with the transfers it affected**. |
| Stretch | **Time-to-limit forecast** at the current rate. |
| Operational events | **A participant approaches its liquidity limit** → generate a proactive operational warning. **A DFSP stops responding to requests** → identify the affected participant and generate an alert. |
| Acceptance (whole track) | Events injected live, detected, reported to the support channel with the affected scope named; alert clears on recovery; the run repeats from configuration only and is documented for reuse. |
| Mocks allowed | Transaction volume, baseline period (minutes instead of weeks), ticketing tool (webhook or email inbox). **The hub, the participants' adapters and the measurements must be real.** |

---

## 3. The existing project you are extending

Open the repository and read `README.md`, `docs/ARCHITECTURE.md`, `docs/AUDIT.md`, `docs/TESTING.md` and `docs/GRAFANA.md` first. Then run the test suite (`python -m pytest`) and confirm it passes **before** you change anything. Record the result.

| Part | Where | Keep this convention |
|---|---|---|
| Command line | `switchpulse.py` with `check`, `baseline`, `render`, `deploy`, `incident` | Add Participant Watch to these commands. Do not create a second CLI. |
| All settings | `config/switchpulse.yaml` + overlays `config/sandbox.yaml`, `config/local.yaml` | Add a new `participant_watch:` section. Every threshold, window and name lives in config. |
| Every query | `pulse/queries.py` (classes `Sql`, `Prom`) | Single source of every SQL and PromQL expression. Add yours here. |
| Dashboard + alerts | `pulse/render.py` | Generated, never hand-edited. Add a new dashboard row and new rules here. |
| Grafana API | `pulse/grafana.py`, `pulse/commands.py` | Deploy uses `notification_settings.receiver` (per-rule routing). **Never modify notification policies, data sources or anything outside the team's folder.** |
| Baseline | `config/baseline.yaml`, written by `baseline` | Extend it. Do not create a separate baseline mechanism. |
| Test tools | `tools/loadgen.py` (rate-capped real P2P load, failure injection), `tools/delay_proxy.py` | Reuse and extend them. |
| Tests | `tests/` with simulated data clearly marked in `tests/fixtures.py` (SQLite ledger schema, mock Grafana, mock SDK) | Add tests for everything you build. |
| Previous exporter | `extras/participant-watch/hub-exporter/` (admin API → Prometheus; tested only against a mock) | Review it and reuse it if your chosen architecture needs it. Its auth header must move to an environment variable. |
| Ready-to-import dashboard | `grafana/switchpulse-dashboard.json` | Regenerate it after your changes. A test checks it is current. |

Existing rules that also apply to your work:
- Unique `team` id in every UID, title and label, because the Grafana is shared with other teams.
- Secrets only in `.env`, never in code or config.
- "No data" must never look healthy. Use explicit NO DATA and a monitoring-blind rule.
- Division by zero handled. Counts use `COUNT(DISTINCT transferId)`.
- Grafana VS Code tasks in `.vscode/tasks.json`. Add tasks for the new commands.

---

## 4. Verified Mojaloop facts (from central-ledger source code)

These facts come from `mojaloop/central-ledger`. **VERIFY** each one against the sandbox's actual version: run the calls and compare.

### 4.1 Central ledger administration API (central-ledger service, admin port, usually 3001)

| Call | Returns (current code) |
|---|---|
| `GET /participants` | list of participants: `name`, `isActive`, `accounts`, … |
| `GET /participants/{name}/accounts` | per currency and ledger account type: `ledgerAccountType` (`POSITION` / `SETTLEMENT`), `currency`, `value`, **`reservedValue`**, `isActive`, `changedDate` |
| `GET /participants/{name}/positions` | `[{currency, value, changedDate}]` (an object instead of an array when `?currency=` is given). **No reservedValue.** |
| `GET /participants/{name}/limits` | `[{currency, limit: {type: "NET_DEBIT_CAP", value, alarmPercentage}}]` |
| `GET /participants/limits` | limits for all participants in one call |
| `PUT /participants/{name}/limits` | **changes a limit. Do not call it without written facilitator approval** (section 8). |

### 4.2 When the hub rejects a transfer for liquidity

From `src/domain/position/prepare.js`, at prepare time for the payer:

```
effectivePosition = position.value + position.reservedValue
liquidityCover    = -1 × settlementAccount.value          (settlement account balance; negative value = funds)
reject 4001 PAYER_FSP_INSUFFICIENT_LIQUIDITY   if liquidityCover − effectivePosition < transferAmount
reject 4200 PAYER_LIMIT_ERROR                  if NDC            − effectivePosition < transferAmount
```

So **two limits** apply: settlement funds (liquidity cover) and the net debit cap. A correct "approaching its limit" warning must use

```
effectiveLimit = min(NDC, liquidityCover)
headroom       = effectiveLimit − effectivePosition
utilisation %  = 100 × effectivePosition / effectiveLimit
```

and must show **which** limit binds. A warning that only watches the NDC can miss a 4001 rejection. Include `reservedValue`, because reserved (in-flight) amounts already count against the limit. **VERIFY** the sign convention of the settlement account on the sandbox (funded DFSP → negative `value`) before relying on it.

The rejected transfer ends as `ABORTED_REJECTED` with error 4001 or 4200 in `transferError` (keyed by `transferId`). Use this to prove that the warning fired **before** the first rejection.

### 4.3 Ledger tables (same MySQL data source Challenge 1 uses)

`participantPosition(participantCurrencyId, value, reservedValue, changedDate)`, `participantLimit(participantCurrencyId, participantLimitTypeId, value, thresholdAlarmPercentage, isActive)`, `participantLimitType(name = 'NET_DEBIT_CAP')`, `participantCurrency(participantCurrencyId, participantId, currencyId, ledgerAccountTypeId)`, `ledgerAccountType(name = 'POSITION' / 'SETTLEMENT')`. The admin API reads these same tables. **VERIFY** `ledgerAccountType` names and ids on the sandbox.

### 4.4 What "a DFSP stops responding" looks like in the hub

| Situation | Signal | Where |
|---|---|---|
| Payee does not accept the hub's prepare callback (down, connection refused, timeout) | callback delivery fails for `dest=<dfsp>` | Prometheus `moja_ml_notification_event_delivery_count{success="false", dest=...}` (name already configured as `metrics.callback_delivery`; **VERIFY** with `check`) |
| Payee accepts the callback but never sends the fulfil | transfer stays `RESERVED` with that payee | ledger: latest state `RESERVED` older than N seconds |
| Transfer reaches its expiry | `EXPIRED_RESERVED` / `EXPIRED_PREPARED`, error 3303 | ledger, after the expiry time (often 60 s+) |
| Payee down during party lookup | the payer SDK times out; **no ledger record** | not visible in the ledger; optional health probe only |

Detection must therefore combine **callback failures per DFSP** (fast) and **stuck reserved transfers per payee** (works even when callbacks are accepted). Expiries confirm it. The alert must **name the DFSP** and link to or list the **affected transfer IDs**.

---

## 5. Architecture decision: make it first, write it down

Grafana cannot call the admin API by itself. Decide with the team, after running `check` on the sandbox, and record the decision with its reasons in `docs/ARCHITECTURE.md`:

| Option | How | Needs | Trade-off |
|---|---|---|---|
| **A. Admin API exporter** (matches the brief's wording) | `extras/participant-watch/hub-exporter` hardened, running on the **track host**, polling `/participants`, `/accounts`, `/limits`; publishes position, reserved, NDC, settlement balance, effective limit, utilisation per participant and currency | the sandbox Prometheus to scrape it, **or** a Prometheus on the track host added to Grafana as a data source (facilitator action) | real admin API; one more component to run |
| **B. Ledger database** | SQL on the tables in 4.3 through the existing MySQL data source | nothing new | no new infrastructure; not literally "the admin API" |

**Recommended:** implement **B as the working path** (it uses access the team already has) and **A as the brief-aligned collector** if the facilitators can provide a scrape path. Make the source selectable in config (`participant_watch.source: ledger_db | admin_api`). Add a `check` step that reads both and reports any participant where the values differ, which proves B shows the same numbers as the admin API.

---

## 6. What to build

### 6.1 Configuration (`participant_watch:` in `config/switchpulse.yaml`)

At least:

- `source`
- `participants`: list, or empty = all active except Hub
- `currencies`
- `warning_pct`: e.g. 75
- `critical_pct`: e.g. 90
- `min_headroom_amount`: optional absolute floor
- `forecast_window_minutes`
- `time_to_limit_warning_minutes`
- `responsiveness`:
  - `callback_failure_pct`, `callback_min_attempts`, `window_minutes`
  - `stuck_reserved_seconds`, `stuck_min_transfers`
- `pending_for` per rule
- `admin_api_url` (environment variable name only; no URL or token in config)

Validate the new section in `pulse/config.py` and add validation tests.

### 6.2 Queries (`pulse/queries.py`)

- Per participant and currency: position value, reservedValue, NDC, settlement balance, liquidity cover, effective limit, **binding limit** (`NDC` or `SETTLEMENT`), headroom, utilisation %. Handle missing NDC or a missing settlement account as NO DATA, not as 0 %.
- Time-to-limit (stretch): from the position trend over `forecast_window_minutes`. Shown only when the position is rising. Never negative or infinite.
- Responsiveness per DFSP:
  - callback failure % with a minimum number of attempts
  - count of transfers whose latest state is `RESERVED` for longer than `stuck_reserved_seconds`, per payee
  - expiries (3303) per payee
- Affected transfers for a named DFSP: stuck, expired and aborted, with transfer ID, role (payer/payee), amount, state, error and age.

### 6.3 Dashboard: new row "Challenge 2: Participant watch"

- Liquidity table per participant: position, reserved, NDC, settlement funds, binding limit, headroom, utilisation % (coloured at warning/critical), minutes to limit.
- Utilisation % over time per participant, with warning and critical lines.
- DFSP status timeline: responding / degraded / not responding.
- Callback failure % and response time per DFSP (reuse the Challenge 1 panel if possible, and do not duplicate it).
- Stuck-reserved count per payee.
- Affected transfers for the selected participant (reuse the `participant` variable).
- Keep the Incidents row showing Challenge 2 alerts too.

### 6.4 Alert rules (generated, routed to the team's contact point)

| Rule | Fires when | Message must name |
|---|---|---|
| Liquidity warning | utilisation ≥ `warning_pct` (or headroom below the floor) for `pending_for` | participant, currency, %, headroom, binding limit (NDC or settlement funds) |
| Liquidity critical | utilisation ≥ `critical_pct` | same |
| Time to limit (stretch) | forecast minutes ≤ `time_to_limit_warning_minutes` | participant, minutes left, current rate |
| Participant not responding | callback failure % ≥ threshold (with minimum attempts) **or** stuck reserved ≥ `stuck_min_transfers` | the DFSP, number of affected transfers, dashboard link filtered to that DFSP |
| Participant-watch blind | the liquidity feed returns no data | data source / collector problem |

- Labels must include `event`, `participant`, `currency` (where relevant), `team` and `severity`.
- Every rule must resolve when the condition clears.
- Extend `switchpulse.py incident` with `--participant NAME`, so it lists that DFSP's affected transfers for the support ticket.

### 6.5 Baseline

Extend `baseline` to record, per participant: normal utilisation range, normal position change rate, normal callback response time and failure %, and normal stuck count (should be 0). Use the baseline to show "normal" on the dashboard and to sanity-check thresholds. The liquidity warning stays threshold-based, because a limit is absolute.

---

## 7. Tests

### 7.1 Automated (simulated data, clearly marked)

Extend `tests/fixtures.py` with `participantPosition`, `participantLimit`, `participantLimitType` and `ledgerAccountType`, plus settlement accounts. Test at least:

- Effective limit is min(NDC, liquidity cover), and the binding limit is reported correctly.
- reservedValue is included.
- Missing NDC or missing settlement account gives NO DATA, never 0 %.
- Utilisation and headroom are correct at the thresholds.
- Time-to-limit: rising, flat and falling positions (no forecast when flat or falling).
- Responsiveness:
  - callback failure % with the minimum-attempts gate
  - stuck-reserved detection by age
  - completed transfers are not counted as stuck
  - affected-transfer listing per DFSP
- Generated rules: valid PromQL/SQL, correct thresholds from config, labels present, unique UIDs, links to existing panels.
- Exporter (if built): parses the real response shapes in 4.1, survives an unreachable API, takes its token from the environment.
- `check` reports admin-API vs ledger differences.

### 7.2 Live scenario tests on the sandbox: Test C and Test D

Add both to `docs/TESTING.md`, with expected and **actual** results and evidence.

**Test C: participant approaches its liquidity limit**
1. Normal load. Liquidity panel at baseline, no alert.
2. Raise the position of **the team's own payer DFSP** with one-way load (`loadgen.py`, payer → payee only), within the 2 transfers/s cap.
3. Choose the safest way to reach the warning zone in minutes:
   - (a) one-way load against the existing cap, if it is low enough; or
   - (b) **only with written facilitator approval:** temporarily lower that DFSP's NDC using `PUT /participants/{name}/limits`. Write a script that saves the original limit to `evidence/` first and restores it afterwards, and run the restore even if the test fails.
4. Expected: warning, then critical, **before the first 4001/4200 rejection**. Prove it with the alert timestamps against the first `ABORTED_REJECTED` time in the ledger.
5. Recovery: stop the one-way load and/or run reverse load (payee → payer), or restore the limit. The alerts resolve.
6. Repeat from configuration only.

**Test D: a DFSP stops responding**
1. Normal load to the team's own payee DFSP. Status "responding".
2. Make that payee unresponsive in a controlled way, **only for a DFSP the team controls**. In order of preference:
   - (a) stop the team's own payee simulator or SDK container;
   - (b) add a "blackhole" mode to `tools/delay_proxy.py` (accept the connection and never answer, or answer 503) where the proxy already sits;
   - (c) re-point the payee's hub endpoint only with facilitator approval.
3. Expected: "participant not responding" fires, naming the DFSP and its affected transfers. `incident --participant` lists them.
4. Recovery: restart or remove the fault. The alert resolves. Stuck transfers expire or complete.
5. Repeat from configuration only.

---

## 8. Safety rules (non-negotiable)

- The sandbox is shared by all tracks. Faults only on DFSPs the team controls. Never on the hub or another team's DFSP.
- Do not change any limit, endpoint, settlement account or participant setting without **written** facilitator approval. Record the original value first, and restore it.
- Do not deposit or withdraw settlement funds.
- Load at most 2 transfers/s (`load.max_rate_per_second`) unless the facilitators approve more.
- Never touch Grafana notification policies, data sources or other teams' folders.
- No secrets in code, config or git. Admin API credentials, if needed, go in `.env`.
- Never present simulated data as sandbox measurements. Never report a test as passed unless you ran it.

---

## 9. How to work and report

1. **Inspect**: read the repo and docs, run the tests, run `check` on the sandbox. Report what exists, and what the sandbox actually exposes (admin API reachable? which account types, which metric names, which DFSPs does the team control?).
2. **Plan**: present a short prioritised plan, including the architecture decision (section 5) and the list of facilitator approvals needed. Wait for the team's go-ahead before any action from section 8.
3. **Implement** in small, reviewable steps, keeping Challenge 1 green after each step.
4. **Validate**: run the automated tests, then `render`, then `deploy --dry-run`, then `deploy`, then Test C and Test D live. Save the evidence.
5. **Final report**:
   - what changed (files)
   - what works, and how you verified it
   - what was simulated vs real
   - actual test results with timestamps
   - what remains incomplete
   - blockers that need facilitators

### Acceptance checklist (do not declare done until each is verified)

- [ ] Challenge 1 tests and behaviour unchanged
- [ ] Liquidity view per participant from real sandbox data, including reserved amounts and the binding limit
- [ ] Liquidity warning fires **before** the first rejection in Test C (timestamps prove it)
- [ ] Critical alert, and time-to-limit forecast (stretch)
- [ ] Participant-not-responding alert names the DFSP and its affected transfers in Test D
- [ ] Alerts delivered to the support channel; all resolve on recovery
- [ ] NO DATA never shown as healthy; a blind alert exists for the new feed
- [ ] Thresholds and windows only in config; `deploy` reproduces everything
- [ ] Automated tests added and passing; live results recorded in `docs/TESTING.md` with evidence
- [ ] README, ARCHITECTURE (diagram updated), GRAFANA and TESTING docs updated; dashboard JSON regenerated

---

## 10. Questions to put to the facilitators early

1. Confirmation in writing that all three challenges are expected.
2. Admin API URL for central-ledger, and whether it is reachable from the track host. Credentials, if any.
3. Can the sandbox Prometheus scrape an exporter on the track host? Or may we add a track-host Prometheus as a Grafana data source?
4. Which DFSPs (payer and payee) does our team control for fault injection?
5. Is lowering a DFSP's NDC for Test C permitted? If so, for which DFSP, and what value range?
6. The transfer expiry time used by the SDKs, so we can tune `stuck_reserved_seconds`.
7. A read-only MySQL user covering the participant and limit tables, if this is not already granted.

---

## 11. Not in this prompt (separate follow-ups)

- Challenge 1 stretch goal (abnormal volume increase and emerging capacity constraint): not yet implemented.
- Challenge 3 (Service impact and diagnostics): next prompt.
