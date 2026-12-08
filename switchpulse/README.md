# SwitchPulse

Mojaloop hub monitoring for **Track 3 – Hub Operations & Observability**, Mojaloop Hackathon Liberia 2026.

SwitchPulse measures normal traffic and watches three operational events:

| Event | Measured from | Alert names |
|---|---|---|
| **1. Transaction failure rate rises** | central ledger database (`transferStateChange`, `transferError`) | failing payer → payee corridor, error codes, link to the failed transfer IDs |
| **2. Transaction latency rises** | Mojaloop Prometheus histograms | p95 vs baseline, the **phase** that slowed down (probable source), the **DFSP** that slowed down |
| **3. A service becomes unavailable** | kube-state-metrics replica counts, container restart counters, and verified Istio metrics | affected component and configured flows, missing telemetry, service latency and probable source |

Everything is driven by `config/switchpulse.yaml`; the Grafana dashboard and alert rules are generated from it and pushed by API. No machine learning is used: the baseline is a measured average over a normal-load window, and alerts are threshold rules relative to it.

## Contents

```
switchpulse.py            command line: check | baseline | render | deploy | incident
pulse/                    the code (queries, renderer, Grafana client, commands)
config/switchpulse.yaml   all settings: team id, thresholds, windows, metric names
config/sandbox.yaml       overlay for the shared hackathon Grafana
config/local.yaml         overlay for a local Grafana
config/baseline.yaml      written by `baseline` (the measured normal behaviour)
tools/loadgen.py          real P2P test traffic through the payer SDK or signed Pivotal connector
tools/delay_proxy.py      controlled latency in front of your own payee backend
local/                    docker compose for a local Grafana (optional own Prometheus)
tests/                    automated tests (simulated data, clearly marked)
docs/                     AUDIT, ARCHITECTURE, GRAFANA, TESTING, RUNBOOK
evidence/                 test logs and screenshots for the submission
extras/participant-watch/ optional central-ledger admin API exporter
```

## Prerequisites

- Python 3.9+ and `pip install -r requirements.txt`
- Grafana authentication through `GRAFANA_TOKEN` or `GRAFANA_USER` / `GRAFANA_PASSWORD`. The hackathon account has Viewer access with admin rights limited to the existing `hackathon-team2` folder; API permissions may still prevent deployment.
- The shared workspace's Prometheus data source (UID is recorded in `config/sandbox.yaml`). The sandbox has no MySQL source, so central-ledger panels and SQL alert rules are disabled there. A read-only `central_ledger` MySQL source is optional for enabling those panels.
- For test traffic: either the payer SDK outbound URL or the Pivotal connector URL, party IDs,
  and (for Pivotal) the payer's private key file in the ignored `keys/` directory
- Docker, only for the optional local Grafana

## Quick start (shared hackathon Grafana)

```bash
pip install -r requirements.txt
cp .env.example .env              # fill in Grafana settings and SDK/Pivotal test-traffic settings
# config/sandbox.yaml targets Team 2's existing folder and verified Prometheus source

python switchpulse.py --profile sandbox check      # checks Prometheus; skips unavailable central-ledger SQL
python switchpulse.py --profile sandbox deploy     # dashboard + Prometheus rules; no contact point or folder creation

python tools/loadgen.py --phase baseline --minutes 20   # normal traffic (1 transfer/s)
python tools/loadgen.py --mode pivotal --phase smoke --once --amount 1
python tools/loadgen.py --mode pivotal --phase sandbox --minutes 2 --rate 0.5 --amount 1
python switchpulse.py --profile sandbox baseline       # per-leg latency baselines (prepare count gates samples)
python switchpulse.py --profile sandbox deploy         # thresholds + baseline lines now come from the measurement
```

If deployment is denied, the CLI writes `build/dashboard-import.json` and `build/alert-rules.json` with manual setup steps. Ask facilitators for the minimum folder-scoped dashboard/alert-rule API permissions needed; do not request or create notification policies.

## Local development

Local Grafana in Docker, pointed at the sandbox Prometheus and database (no duplicate Prometheus unless you choose the `own-prometheus` profile):

```bash
cp .env.example .env.local        # set GRAFANA_URL=http://localhost:3000, GRAFANA_USER/PASSWORD,
                                  # PROMETHEUS_URL, MYSQL_* (read-only)
cd local && docker compose --env-file ../.env.local up -d && cd ..
python switchpulse.py --profile local --env-file .env.local check
python switchpulse.py --profile local --env-file .env.local deploy
```

Without sandbox access you can still run the automated tests, which use simulated data:

```bash
pip install -r requirements-dev.txt
python -m pytest
```

## Challenge 2: Participant Watch

Participant Watch extends the same CLI and dashboard:

- `participant_watch.source: ledger_db` uses central-ledger position, reserved position, NDC and settlement accounts through the MySQL data source.
- `participant_watch.source: admin_api` uses the optional `hub-exporter`; set `SWITCHPULSE_ADMIN_API_URL` and, when required, `SWITCHPULSE_ADMIN_API_TOKEN`, then expose its Prometheus endpoint to the configured Prometheus.
- With the admin API URL configured, `check` performs a read-only comparison against the ledger snapshot. In `admin_api` mode it also checks exporter metrics and poll health.
- Position trend and time-to-limit forecasting require the admin API exporter. The ledger source is a current snapshot and does not fabricate a trend.
- Liquidity uses position + reserved position versus the lower effective limit (NDC or settlement liquidity cover).
- Responsiveness combines callback failures and callback timing per destination, both gated by the configured minimum attempts. The status panel distinguishes `Responding`, `Not responding` and `NO TRAFFIC`.
- When `ledger_db.enabled: false`, the dashboard keeps callback monitoring and shows one collapsed row describing the SQL panels that require central-ledger access; it generates no SQL alert rules.
- `python switchpulse.py incident --participant <DFSP>` includes affected stuck, expired and aborted transfers.

`NO DATA` means the selected source is unavailable or not configured; it must not be interpreted as healthy. Live participant fault tests require written facilitator approval.

## Challenge 3: Service impact and diagnostics

The generated **Challenge 3: Service impact and diagnostics** row reports Discovery,
Agreement, Transfer and Settlement status from kube-state-metrics deployment and
StatefulSet replicas. `available/spec` determines UP, DEGRADED and DOWN; pod restart
increases can mark a component RESTARTING. Missing kube-state-metrics becomes NO DATA
and raises a service-health-blind alert rather than displaying a healthy state.

`service_impact.components` in `config/switchpulse.yaml` is the editable service-to-flow
map. Workload names and metric families were verified read-only in the sandbox, but
relationships marked `mapping_status: assumed` are proposals—not a live call graph.
The inactive `moja-centralledger-handler-transfer-position` at 0/0 is explicitly
`expected: false`; the running `moja-handler-pos-batch` is not asserted to replace it.
Error-log rates remain disabled until the Loki signal is freshly verified.

Latency diagnostics include configured phase averages, DFSP callback time, Istio p95
and 5xx share for the verified workloads, and a ranked probable-source table when
baselines exist. The table joins each latency candidate to its mapped component state.
The component and latency-source alerts carry links to [docs/RUNBOOK.md](docs/RUNBOOK.md).
Do not scale, stop or delete shared sandbox services for a fault test. The Test E
facilitator request and acceptance criteria are documented in [docs/TESTING.md](docs/TESTING.md).

## Commands

| Command | What it does | Changes anything? |
|---|---|---|
| `check` | Grafana reachable, data source UIDs and configured Prometheus metrics; checks central-ledger tables/clock only when `ledger_db.enabled` | no |
| `baseline [--start T --end T] [--force]` | measures p95 and sample counts for each latency leg, configured phases and callbacks; also records available Istio service p95s; checks ledger data only when enabled | writes `config/baseline.yaml` |
| `render` | writes `build/dashboard.json`, `build/alert-rules.json`, and a contact-point definition only in `create` mode | local files only |
| `deploy [--dry-run]` | verifies and deploys to the configured existing folder; contact-point behavior follows `grafana.contact_point.mode`; prints manual fallback steps if Grafana refuses | dashboard and alert rules in the configured folder only; **never creates folders or touches notification policies/data sources** |
| `incident [--minutes N]` | prints the affected corridors, error codes, slow corridors and failed transfer IDs for a support ticket | no |

## Configuration you will touch

| Setting | Meaning | Default |
|---|---|---|
| `team` | unique id on the shared Grafana | `switchpulse` |
| `baseline.observation_minutes` | normal-load window to measure | 20 |
| `failure_rate.min_threshold_pct`, `margin_pct` | alert when failure % > max(min, baseline + margin) | 5, 5 |
| `failure_rate.window_minutes`, `min_completed_in_window` | evaluation window and minimum traffic to judge | 5, 10 |
| `latency.factor`, `min_threshold_seconds` | alert when p95 > max(min, baseline × factor) | 2.0, 0.5 s |
| `latency.phase_factor` | a phase or DFSP is the probable source above this × its baseline | 2.0 |
| `metrics.latency_legs` | histogram metric stems for independent prepare/fulfil p95s | verified sandbox metrics |
| `metrics.phases` | optional phase histograms (only configured phases render) | discovery, transfer_prepare, transfer_fulfil |
| `ledger_db.enabled` | controls all central-ledger SQL panels and rules | `false` in the sandbox profile |
| `service_impact.components` | deployment/StatefulSet-to-flow map, severity, expected status and runbook section | sandbox names, with unconfirmed relationships flagged |

After any change: `deploy` again.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `check`: metric not found, with candidates | The sandbox's Mojaloop version uses another prefix. Copy the suggested name into `metrics` in config. |
| `check`: missing tables | The MySQL data source does not point at `central_ledger`; disable `ledger_db` only when intentionally operating without it. |
| `check`: database clock is not UTC | Dashboard SQL time filters assume UTC. Ask the facilitators, or set the data source's time zone. Alert rules use the DB clock and are not affected. |
| Panels show **NO DATA** | That feed is missing; it does **not** mean healthy. Check the "Latency samples" and "Last transfer recorded" panels and the monitoring-blind alerts. |
| `deploy`: HTTP 403 | Folder/API permissions are insufficient. The CLI writes manual-import JSON and lists each rule; ask facilitators for folder-scoped dashboard and alert-rule API access. |
| `baseline` refuses | A leg has fewer than `min_latency_samples_per_leg`, cannot produce p95, or reaches the 5 s histogram ceiling. Run longer normal traffic. |
| Loadgen: all transfers fail | Wrong SDK URL or party IDs; try one transfer with `--minutes 0.02`. |

## Documentation

- [docs/AUDIT.md](docs/AUDIT.md): audit of the starting kit and what was changed
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): components, data flow, metrics and alerting
- [docs/GRAFANA.md](docs/GRAFANA.md): data sources, panels, alerts, manual import
- [docs/TESTING.md](docs/TESTING.md): Test A and Test B procedures, expected and actual results
- [docs/RUNBOOK.md](docs/RUNBOOK.md): first-response steps for every configured Challenge 3 component

## SwitchPulse web dashboard

The separate React dashboard complements the existing Grafana dashboard; it does not
edit, replace, or deploy Grafana content. The read-only Python API queries the same
Prometheus and Loki data sources through Grafana's existing data-source API:

```mermaid
flowchart LR
  Browser[React + Vite dashboard] -->|same-origin /api| API[Python read-only API]
  API -->|Grafana API, server-side token| Grafana[Shared Grafana]
  Grafana --> Prom[(Prometheus)]
  Grafana --> Loki[(Loki)]
  Browser -->|opens in a new tab| Existing[Existing SwitchPulse Grafana dashboard]
```

### Run locally

Requirements: Python 3.9+, Node.js 20+, and an authorized Grafana Viewer token with
permission to query the existing Prometheus and Loki data sources. The web API binds
to `127.0.0.1`; do not expose it on a public interface.

1. From the `switchpulse` directory, install the existing Python requirements and
   create the ignored local environment file:

   ```powershell
   pip install -r requirements.txt
   Copy-Item .env.example .env
   ```

2. Set `GRAFANA_URL` and `GRAFANA_TOKEN` in `.env`. Keep the token server-side; it is
   never returned by the API or included in frontend assets. Do not copy private
   keys, Postman credentials, or transaction credentials into this file.

3. In one terminal, start the read-only API:

   ```powershell
   python -m pulse.web --profile sandbox
   ```

4. In another terminal, start Vite:

   ```powershell
   Set-Location web-dashboard
   npm install
   npm run dev
   ```

   Open `http://127.0.0.1:5173`. The Vite server forwards only `/api` requests to
   the local Python process. To serve a production build directly from Python, run
   `npm run build` in `web-dashboard`, then open `http://127.0.0.1:8000` while
   `python -m pulse.web --profile sandbox` is running.

### Data behavior and limits

- Prometheus queries use the configured sandbox UID and existing Mojaloop
  `moja_ml_tx_transfer_{prepare,fulfil}_{bucket,count}` histograms/counters,
  `moja_ml_notification_event_delivery_{sum,count}` callback metrics,
  kube-state-metrics replica series, and configured Istio
  `istio_request_duration_milliseconds_bucket` / `istio_requests_total` series.
  Histogram values are displayed as per-leg latency, never end-to-end transfer
  latency; Istio 5xx values remain service-level signals.
- Loki queries use the configured sandbox UID, `namespace="mojaloop"` and the
  observed `service_name` label. Matching log lines are diagnostic samples;
  credential-like values are redacted before display.
- The application does not access MySQL, call participant APIs, or initiate test
  transactions. Terminal transaction outcomes, transfer details, liquidity, and
  reserved-transfer state remain **NO DATA** until real telemetry is exposed.
- No recent callback activity is shown as **NO RECENT ACTIVITY**, not as an
  inactive participant. Kubernetes replica status is not transaction success.
- If Grafana credentials are missing or denied, each affected source reports
  **BLOCKED** or **ERROR** independently; the UI remains usable and does not
  substitute fabricated values. Current alert state is read only when the token
  has alert-read permission.
- Automated checks use mocks; live queries require the authorized server-side
  token. The logged-in browser session alone is not shared with the local backend.
