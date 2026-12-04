# SwitchPulse — technical audit of the starting kit (track3-grafana.zip)

Date: 4 December 2026. Scope: every file in `track3-grafana.zip`, checked against the SwitchPulse brief (Event 1: increasing transaction failure rate; Event 2: increasing transaction latency).

Method: every file read; dashboard and alert queries parsed (PromQL parser, MySQL parser); metric names, table names and API shapes checked against Mojaloop source code (central-ledger, ml-api-adapter, quoting-service, account-lookup-service, mojaloop/helm monitoring dashboards, mojaloop-simulator, api-snippets). No sandbox or Grafana access was available during the audit.

## 1. What the kit contains

| File | Purpose | Entry point |
|---|---|---|
| `docker-compose.yml` | Prometheus, blackbox-exporter, hub-exporter, Grafana | `docker compose up` |
| `grafana/dashboards/mojaloop-hub-ops.json` | 30-panel dashboard covering all three Track 3 options | Grafana import / provisioning |
| `grafana/provisioning/alerting/rules.yaml` | 6 Grafana-managed alert rules | Grafana provisioning |
| `grafana/provisioning/alerting/contact-points.yaml` | webhook contact point + **root notification policy** | Grafana provisioning |
| `grafana/provisioning/datasources/datasources.yaml` | Prometheus + MySQL data sources | Grafana provisioning |
| `prometheus/prometheus.yml` | scrape jobs for Mojaloop services (placeholder hosts) | Prometheus |
| `hub-exporter/exporter.py` | liquidity metrics from the central-ledger admin API | container |
| `config/config.yaml`, `.env.example`, `README.md` | settings and instructions | — |

## 2. Status by function

### Completed and sound (kept)
- Failure-rate SQL logic based on the central ledger's `transferStateChange` table. This is the right source: it counts business failures (rejections, liquidity errors 4001, expiries), which the Prometheus metrics do not.
- p95 end-to-end latency from the `tx_transfer` histogram, in seconds (Mojaloop observes `ms / 1000`).
- Per-phase latency panel (lookup, quote, prepare, position, fulfil, callback delivery): the right idea for "probable source".
- Per-DFSP callback time using the `dest` label of `notification_event_delivery`. This is the only Prometheus metric that carries a participant label.
- "Affected transactions" table with payer, payee, amount, state.
- Division by zero handled in SQL with `NULLIF(...,0)`.

### Incomplete
- **Baseline**: only free-text boxes on the dashboard. No capture mechanism, no record of the observation window or sample size, and the alert rules do not use it.
- **Thresholds**: defined twice (dashboard boxes and `rules.yaml`), with nothing keeping them in step. The latency alert is a fixed 2 s, not tied to the baseline.
- **Affected scope in alerts**: the failure alert names the payee only. The latency alert names nothing (no phase, no participant).
- **Test process**: described in a table, but no load generator, no fault-injection tool and no recorded results.
- **Deployment to the hosted Grafana** (grafana.hackathon.paynana.org): manual clicks only, so it is not repeatable from configuration.

### Missing
- Active-alerts panel and incident/recovery history on the dashboard.
- Successful and failed transfer counts (only the percentage).
- Failure breakdown by participant and by error code.
- A check that the expected metrics, tables and data sources exist on the sandbox.
- Detection of *missing* data (see technical errors E4, E5).
- Architecture and testing documentation.

### Out of scope for SwitchPulse (moved, not deleted)
Liquidity monitoring (hub-exporter), DFSP-down detection, the blackbox exporter and the service-impact row serve Track 3 options 2 and 3, not the two selected events. They are moved to `extras/participant-watch/` and are not started by default.

## 3. Technical errors

| # | Error | Effect | Fix |
|---|---|---|---|
| E1 | **Metric names assumed, not verified.** Current Mojaloop code uses per-service prefixes (`moja_cl_`, `moja_ml_`, `moja_qs_`, `moja_als_`); the Helm charts override the prefix to `moja_`; Mojaloop's own dashboards query `moja_ml_tx_transfer`. The real names depend on the version deployed on the sandbox. | Panels and alerts may show "No data" on the sandbox. | All metric names moved to `config/switchpulse.yaml`; new `check` command lists which ones exist on the sandbox and suggests the right ones. |
| E2 | **Wrong join to `transferError`.** In current central-ledger (migration `910100_feature904DDL`) `transferError` is keyed by `transferId`, and its `transferStateChangeId` points to the intermediate error state, not the final `ABORTED_*` state. | Error codes would be blank for most failed transfers. | Join on `transferId`. |
| E3 | **Counting state changes instead of transfers.** `SUM(state IN (...))` counts rows; a retried or duplicated state change would be counted twice. | Possible double counting. | `COUNT(DISTINCT transferId)` per outcome. |
| E4 | **No data looked healthy.** All alert rules had `noDataState: OK`; `histogram_quantile` returns NaN with no traffic, which compares false; the stat panels show a neutral "No data". | A dead feed or stopped load is indistinguishable from a healthy hub. | Two "monitoring blind" rules (no finished transfers / no latency samples) that alert on no data; panels show "NO DATA" explicitly; latency-samples and last-transfer panels. |
| E5 | **SQL time zone mismatch.** The MySQL data source forced `timezone: +00:00` while the alert SQL used `NOW()`; central-ledger writes `createdDate` with the database's own clock. If the DB is not on UTC the 5-minute window is shifted. | Missed or phantom alerts. | Time-zone override removed; `check` compares DB `NOW()` with the newest `createdDate`. |
| E6 | **Latency includes failed transfers.** p95 used all `tx_transfer` samples. | Errors and timeouts distort the latency baseline. | Filter `success="true"`. |
| E7 | **Histogram resolution not documented.** Mojaloop's default buckets are 0.01, 0.05, 0.1, 0.5, 1, 2, 5 s; p95 is interpolated between them and cannot exceed 5 s. | A 0.3 → 0.4 s change is barely visible; a 10 s delay reads as ≈5 s. | Documented on the panels; `baseline` refuses a window whose p95 sits at the 5 s ceiling; ledger-based duration per corridor added as a cross-check. |
| E8 | **Fixed dashboard UID `mojaloop-hub-ops`.** On a shared Grafana a second team importing it overwrites the first; alert links depend on the UID. | Teams overwrite each other. | UID, title and labels derived from `team` in config. |
| E9 | **Alert rules reference data-source UIDs `hub-prometheus` / `hub-mysql`**, which only exist in the local stack. | Rules cannot be loaded into the hosted Grafana. | Real UIDs resolved from config / the `check` command; rules deployed by API. |
| E10 | **`contact-points.yaml` replaces the root notification policy.** On a shared Grafana this would reroute every team's alerts. | Would disrupt other teams. | Removed. Rules use per-rule routing (`notification_settings.receiver`), so the shared policy tree is untouched. |
| E11 | Generator script not shipped; dashboard JSON hand-edited. | Config and dashboard drift. | `switchpulse.py render` builds the dashboard and rules from config. |
| E12 | Local Prometheus scrapes placeholder `*.sandbox.local` hosts that laptops cannot reach. | Local stack shows nothing. | Local Prometheus made optional; default uses the sandbox's existing Prometheus (no duplicate service). |

## 4. Security concerns

| Concern | Fix |
|---|---|
| Grafana admin password defaults to `admin` | Required variable, no default; local stack only. |
| Ports published on all interfaces | Bound to `127.0.0.1`. |
| `latest` image tags | Pinned versions. |
| No `.gitignore`; `.env` could be committed | `.gitignore` added for `.env*` (except examples) and `build/`. |
| Exporter auth header stored in `config.yaml` | Exporter moved to `extras/` and not deployed; its README says to move the header to an environment variable before use. SwitchPulse itself reads every secret from the environment. |
| Root notification policy overwritten on shared Grafana (E10) | Removed. |
| Load could be sent at any rate to the shared sandbox | Load generator capped at 2 transfers/s unless explicitly raised; failure injection limited to the simulator's documented test rule. |

## 5. What works locally vs what depends on the sandbox

| Works locally (verified in this workspace) | Needs the sandbox / facilitators |
|---|---|
| Config loading, dashboard and rule rendering | Real metric names (run `check`) |
| SQL logic (failure %, counts, affected transfers, durations) on a test database with the central-ledger schema | Read-only MySQL access to `central_ledger` |
| Baseline calculation and deployment logic against a mock Grafana API | Grafana service-account token (Editor) for grafana.hackathon.paynana.org |
| Load generator and delay proxy against local mock services | Payer SDK URL, payee party IDs, simulator rule for amount 123 |
| | Permission to place the delay proxy in front of the team's own payee backend |
