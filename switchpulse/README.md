# SwitchPulse

Mojaloop hub monitoring for **Track 3 – Hub Operations & Observability**, Mojaloop Hackathon Liberia 2026.

SwitchPulse learns what normal looks like on the hub, then watches two operational events and alerts the support team before a participant has to call:

| Event | Measured from | Alert names |
|---|---|---|
| **1. Transaction failure rate rises** | central ledger database (`transferStateChange`, `transferError`) | failing payer → payee corridor, error codes, link to the failed transfer IDs |
| **2. Transaction latency rises** | Mojaloop Prometheus histograms | p95 vs baseline, the **phase** that slowed down (probable source), the **DFSP** that slowed down |

Everything is driven by `config/switchpulse.yaml`; the Grafana dashboard and alert rules are generated from it and pushed by API. No machine learning is used: the baseline is a measured average over a normal-load window, and alerts are threshold rules relative to it.

## Contents

```
switchpulse.py            command line: check | baseline | render | deploy | incident
pulse/                    the code (queries, renderer, Grafana client, commands)
config/switchpulse.yaml   all settings: team id, thresholds, windows, metric names
config/sandbox.yaml       overlay for the shared hackathon Grafana
config/local.yaml         overlay for a local Grafana
config/baseline.yaml      written by `baseline` (the measured normal behaviour)
tools/loadgen.py          real P2P test traffic through the payer SDK, with failure injection
tools/delay_proxy.py      controlled latency in front of your own payee backend
local/                    docker compose for a local Grafana (optional own Prometheus)
tests/                    automated tests (simulated data, clearly marked)
docs/                     AUDIT, ARCHITECTURE, GRAFANA, TESTING
evidence/                 test logs and screenshots for the submission
extras/participant-watch/ optional central-ledger admin API exporter
```

## Prerequisites

- Python 3.9+ and `pip install -r requirements.txt`
- A Grafana **service-account token with the Editor role** on grafana.hackathon.paynana.org (ask the facilitators)
- On that Grafana: a Prometheus data source scraping the Mojaloop services, and a **read-only MySQL data source on `central_ledger`**
- For tests: the payer DFSP's SDK scheme adapter outbound URL and two test party IDs
- Docker, only for the optional local Grafana

## Quick start (shared hackathon Grafana)

```bash
pip install -r requirements.txt
cp .env.example .env              # fill in GRAFANA_TOKEN, ALERT_WEBHOOK_URL, SDK + party IDs
# edit config/sandbox.yaml: pick a team id no other team uses

python switchpulse.py --profile sandbox check      # lists data source UIDs and checks metric names
# paste the two UIDs into config/sandbox.yaml; fix metric names if check suggests others; re-run check

python switchpulse.py --profile sandbox deploy     # dashboard + alerts with the configured minimum thresholds

python tools/loadgen.py --phase baseline --minutes 20     # normal traffic (1 transfer/s)
python switchpulse.py --profile sandbox baseline   # measures the 20 minutes just run
python switchpulse.py --profile sandbox deploy     # thresholds + baseline lines now come from the measurement
```

Then follow [docs/TESTING.md](docs/TESTING.md) for Test A (failure rate) and Test B (latency).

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
- Responsiveness combines callback failures and the latest `RESERVED` state per payee.
- `python switchpulse.py incident --participant <DFSP>` includes affected stuck, expired and aborted transfers.

`NO DATA` means the selected source is unavailable or not configured; it must not be interpreted as healthy. Live participant fault tests require written facilitator approval.

## Commands

| Command | What it does | Changes anything? |
|---|---|---|
| `check` | Grafana reachable, token valid, data source UIDs, configured metrics, ledger tables, DB clock, recent traffic; checks exporter health in `admin_api` mode and compares sources when the admin API URL is configured | no |
| `baseline [--start T --end T] [--force]` | measures failure %, p50/p95, per-phase and per-DFSP times, and available participant snapshots/trends; refuses thin or blind windows | writes `config/baseline.yaml` |
| `render` | writes `build/dashboard.json`, `build/alert-rules.json`, `build/contact-point.json` | local files only |
| `deploy [--dry-run]` | creates/updates the team folder, contact point, dashboard and alert rules; removes rules it no longer generates | your team's folder on Grafana only; **never touches notification policies or data sources** |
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
| `metrics.*` | Mojaloop metric names (they differ between versions; `check` tells you) | Mojaloop Helm dashboard names |

After any change: `deploy` again.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `check`: metric not found, with candidates | The sandbox's Mojaloop version uses another prefix. Copy the suggested name into `metrics` in config. |
| `check`: missing tables | The MySQL data source does not point at `central_ledger`. |
| `check`: database clock is not UTC | Dashboard SQL time filters assume UTC. Ask the facilitators, or set the data source's time zone. Alert rules use the DB clock and are not affected. |
| Panels show **NO DATA** | That feed is missing; it does **not** mean healthy. Check the "Latency samples" and "Last transfer recorded" panels and the monitoring-blind alerts. |
| `deploy`: HTTP 403 | Token lacks the Editor role, or alert-rule provisioning is restricted to admins. Ask the facilitators. |
| `baseline` refuses | Not enough traffic in the window, no latency samples, or p95 at the 5 s histogram ceiling. Run longer normal load. |
| Loadgen: all transfers fail | Wrong SDK URL or party IDs; try one transfer with `--minutes 0.02`. |

## Documentation

- [docs/AUDIT.md](docs/AUDIT.md): audit of the starting kit and what was changed
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): components, data flow, metrics and alerting
- [docs/GRAFANA.md](docs/GRAFANA.md): data sources, panels, alerts, manual import
- [docs/TESTING.md](docs/TESTING.md): Test A and Test B procedures, expected and actual results
