# SwitchPulse — Hub Operations & Observability

SwitchPulse is a Mojaloop Hackathon Track 3 project focused on operational
visibility for a payment hub. The repository contains the SwitchPulse Python
monitoring toolkit, a separate read-only React web dashboard, Grafana dashboard
artifacts, monitoring configuration, tests, and Postman transaction-test files.

> **Current access status:** The web dashboard can query Prometheus and Loki
> through Grafana only when its Python backend has authorized server-side Grafana
> credentials. No project-local `switchpulse/.env` file was present during this
> documentation pass. Unless credentials are supplied through the process
> environment, the web dashboard reports its sources as **BLOCKED**. The build
> succeeding does not mean that live sandbox access or a hosted deployment has
> been verified.

## Problem

Hub operators need to see whether a Mojaloop environment is producing useful
telemetry, how key service and request signals are changing, and where to look
when errors occur. A single infrastructure signal is not enough to determine
whether a transfer succeeded: proxy errors, Kubernetes replica counts, callback
activity, and transaction outcomes describe different things.

The current sandbox telemetry does not provide a complete, authoritative
transfer-outcome feed or all participant and state data. Displaying inferred
successes, failures, participant health, or liquidity would therefore be
misleading.

## Proposed solution

SwitchPulse combines:

1. A custom operations web dashboard for the available read-only Prometheus,
   Loki, and Grafana alert data.
2. The existing Grafana dashboard and Python CLI/configuration toolkit for
   monitoring setup, query checks, baseline capture, rendering, and (where
   explicitly authorized) Grafana deployment.
3. Existing Postman collection and environment artifacts for separately
   authorized transaction tests.

The web dashboard labels unavailable data instead of manufacturing values. It
does not initiate transactions or change shared infrastructure.

## Objectives

- Surface real service, latency, callback, and diagnostic-log signals available
  from the configured monitoring sources.
- Keep transaction outcome and participant information distinct from
  infrastructure measurements.
- Make data-source access and missing telemetry visible to operators.
- Complement Grafana without replacing or modifying it from the web application.
- Provide a safe foundation for future instrumentation and operational workflows.

## Features and implementation status

| Area | Implemented | Important qualification |
|---|---|---|
| Operations overview | Prepare/fulfil latency percentiles, prepare samples and prepare request rate | Prepare-leg activity is not a completed-transfer count. |
| Transaction monitoring | A dedicated section explaining the telemetry gap | Transfer IDs, payer/payee corridor, final outcomes, and pending counts are not available as a complete feed. |
| Participants | Callback attempts, callback failure percentage after the minimum sample gate, callback latency for configured `team2` and `wallet2` | Callback traffic is not general participant availability. No callback activity is not proof that a participant is down. |
| Service health | Kubernetes Deployment/StatefulSet replica state and configured Istio request latency/HTTP 5xx metrics | Service-to-flow relationships marked `assumed` are proposals, not a discovered dependency graph. HTTP 5xx is not a transaction failure rate. |
| Performance | Prepare/fulfil p50, p95 and p99; p95 trends; prepare request-rate trend | These are operation/leg-level signals, not end-to-end transfer latency. |
| Alerts | Read-only view of current Grafana alerts labelled for the configured team | No active alerts is not proof of health. Rules and notifications are not provisioned by this web app. |
| Logs | Loki diagnostic lines with service, severity, error code and transfer ID when present; local search/filter; common sensitive patterns redacted | Log matches are partial diagnostics, not a complete transaction or failure ledger. |
| Refresh and navigation | 15m/1h/6h/24h ranges, 10s/30s/1m/manual refresh, last-successful-update indicator and shared Grafana link | The Grafana link requires the user's own authorized access. |
| Python toolkit | CLI for configured checks, baseline capture, dashboard/rule rendering, Grafana deployment, and incident output | Some older CLI features support optional central-ledger SQL; the sandbox profile disables that source. This is separate from the web API. |

## Technology stack

- **Backend:** Python 3, `requests`, PyYAML, and the Python standard-library
  HTTP server.
- **Frontend:** React 19, TypeScript, Vite 6, Tailwind CSS, Recharts, and
  Lucide React.
- **Monitoring interfaces:** Prometheus and Loki queried via the existing
  Grafana data-source query API; Grafana's alert API is read-only in the web
  dashboard.
- **Tests:** pytest, PromQL parser, and SQL parser among the development
  dependencies.
- **Optional local infrastructure:** Docker Compose configuration for a local
  Grafana and an optional Prometheus profile.

The web client does not connect directly to Prometheus or Loki and does not
receive Grafana credentials.

## Architecture and data flow

```mermaid
flowchart LR
  Hub[Mojaloop hub and services] -->|exposed metrics| Prom[(Prometheus)]
  Hub -->|service logs| Loki[(Loki)]
  Prom --> PDS[Grafana Prometheus data source]
  Loki --> LDS[Grafana Loki data source]
  PDS --> G[Grafana]
  LDS --> G
  G -->|authenticated read-only API queries| API[SwitchPulse Python API]
  API -->|same-origin /api| UI[React and Vite dashboard]
  UI -->|opens separately| GD[Existing Grafana dashboard]
  Postman[Authorized Postman test workflow] -. separate test activity .-> Hub
```

The Python API sends fixed Prometheus and LogQL queries to Grafana using the
configured data-source UIDs. Grafana routes those queries to its existing data
sources. The frontend receives only the resulting dashboard data. Postman is a
separate, operator-controlled transaction workflow; the web app never starts
one.

### Signals queried by the web API

The sandbox profile in `switchpulse/config/sandbox.yaml` supplies the existing
Grafana Prometheus and Loki data-source UIDs. The web API uses configured
Prometheus metric families, including:

- Mojaloop prepare/fulfil latency histograms and prepare counters:
  `moja_ml_tx_transfer_prepare_{bucket,count}` and
  `moja_ml_tx_transfer_fulfil_bucket`.
- Callback delivery histogram families:
  `moja_ml_notification_event_delivery_{sum,count}`, grouped by the observed
  `dest` label.
- Kubernetes replica metrics:
  `kube_deployment_status_replicas_available`,
  `kube_deployment_spec_replicas`,
  `kube_statefulset_status_replicas_ready`, and
  `kube_statefulset_replicas`.
- Configured Istio metrics:
  `istio_request_duration_milliseconds_bucket` and `istio_requests_total`.

The Loki query uses the observed `namespace` and `service_name` labels and
filters diagnostic lines matching error, warning, failure, or rejection terms.
The API displays at most 50 matching entries for the selected time range and
redacts common authorization, token, key, password, and phone-number patterns.
This is best-effort display redaction, not a substitute for avoiding sensitive
data in logs.

## Repository layout

```text
.
├── README.md
├── JURY_PRESENTATION.md
├── Hackathon (DFSP transaction).postman_collection.json
├── hackathon.postman_environment.json
├── postman/                         # Postman source exports
├── New folder/                      # Supplied participant/access materials
├── switchpulse/
│   ├── switchpulse.py               # Python CLI entry point
│   ├── pulse/                       # API, Grafana client, queries, renderer
│   ├── config/                      # base config and local/sandbox overlays
│   ├── grafana/                     # dashboard JSON artifact
│   ├── web-dashboard/               # React/Vite app and package lockfile
│   ├── tests/                       # Python tests
│   ├── tools/                       # load generator, delay proxy, discovery
│   ├── local/                        # optional local Grafana/Prometheus config
│   ├── extras/participant-watch/     # optional admin-API exporter
│   ├── docs/                         # architecture, audit, runbook, tests
│   ├── evidence/                     # live-test evidence guidance
│   ├── requirements.txt
│   └── requirements-dev.txt
├── switchpulse-dashboard.json       # additional dashboard JSON copy
└── SwitchPulse_Master_Prompt_*.md   # project challenge briefs
```

`New folder/` and the Postman artifacts may contain sensitive access or test
configuration. Review the repository's tracked files before publishing it.
Do not include real credentials, private keys, personal identifiers, or
unredacted access documents in a public commit.

## Prerequisites

- Python 3.9 or later and pip. Python 3.13 was used for the test run recorded
  below.
- Node.js 20 or later and npm for the web frontend.
- An authorized Grafana URL and a server-side read-only token with permission
  to query the configured Prometheus and Loki data sources for live web data.
- For the optional Python test suite, install `requirements-dev.txt`.
- Docker is needed only for the optional local Compose stack.

## Installation and configuration

From the repository root, in PowerShell:

```powershell
Set-Location switchpulse
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit `switchpulse/.env` locally. For the web dashboard, the relevant settings
are:

| Variable | Purpose |
|---|---|
| `GRAFANA_URL` | Base URL of the Grafana instance hosting the configured data sources. |
| `GRAFANA_TOKEN` | Server-side service-account token allowed to query those sources. |
| `SWITCHPULSE_PROFILE` | Optional default configuration profile; `sandbox` is the default in the sample. |

The Grafana client also supports `GRAFANA_USER` and `GRAFANA_PASSWORD` where
Grafana permits Basic authentication. A token is preferred. Alert reads may
need separate read permission; otherwise only the alert section can be
**BLOCKED**. Do not put credentials in frontend variables, Postman screenshots,
source files, or this README. The `.env` file is ignored by Git.

The sample environment file also documents variables for optional CLI traffic
tools and the optional participant admin API exporter. Those settings are not
required to start the web dashboard. Populate them only for a separately
authorized test, using approved credentials and participant configuration.

## Run the web dashboard locally

Use two PowerShell terminals. In terminal 1, from the repository root:

```powershell
Set-Location switchpulse
python -m pulse.web --profile sandbox
```

The API listens on `127.0.0.1:8000` by default. Its health endpoint is
`http://127.0.0.1:8000/api/health`. It exposes the dashboard data at
`/api/dashboard?range=1h` and serves a production frontend build from
`web-dashboard/dist` when one exists.

In terminal 2:

```powershell
Set-Location switchpulse\web-dashboard
npm.cmd ci
npm.cmd run dev
```

Open `http://127.0.0.1:5173`. Vite forwards `/api` requests to the local Python
API. On systems where `npm` is available directly, the equivalent commands are
`npm ci` and `npm run dev`. The missing or denied Grafana permission state does
not prevent the interface from loading; affected sources are shown as
**BLOCKED** or **ERROR** rather than filled with sample data.

## Tests and production frontend build

From the repository root:

```powershell
Set-Location switchpulse
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Build the type-checked frontend:

```powershell
Set-Location switchpulse\web-dashboard
npm.cmd ci
npm.cmd run build
```

The generated site is written to `switchpulse/web-dashboard/dist`. To serve it
through the Python API, start the API as above and open
`http://127.0.0.1:8000`. The app is designed for local demonstration; do not
expose this unauthenticated local HTTP server on a public interface.

**Verification during this documentation pass:** `npm.cmd run build` completed
successfully. `py -3.13 -m pytest -q` reported **56 passed, 1 failed**. The
failure is
`tests/test_admin_api.py::test_admin_api_dashboard_and_baseline_promql_are_valid`,
which expects `hub_participant_headroom` in generated admin-exporter
expressions. It is outside the web dashboard path and remains unresolved; do not
represent the full test suite as passing.

## Using the dashboards

### Custom web dashboard

1. Start the Python API and Vite frontend, or build the frontend and serve it
   with the API.
2. Check the Prometheus, Loki, and Alerts source badges. **CONNECTED** means
   that source query succeeded; **BLOCKED** means credentials or permission are
   missing; **ERROR** means a source request failed; **NO DATA** means no
   matching values/logs were returned.
3. Select a time range and refresh interval. The summary percentiles and
   callback measures use rolling five-minute query windows; trend charts follow
   the selected range.
4. Read the dashboard as individual signals. Kubernetes replicas describe
   workload state, Istio 5xx describes service requests, callback data
   describes observed callback attempts, and none of these alone proves
   transaction success.
5. Use the Grafana link to open the existing shared dashboard in a separate
   tab, subject to your Grafana account permissions.

The configured Grafana dashboard URL is:
[SwitchPulse Team 2 dashboard](https://grafana.hackathon.paynana.org/d/team2-switchpulse/switchpulse-e28094-hub-operations-team2?orgId=1&from=now-7d&to=now&timezone=browser&refresh=10s).
The repository's URL/configuration does not prove that the remote dashboard is
currently reachable or deployed.

### Python CLI toolkit

The CLI is a separate interface. From `switchpulse/`:

```powershell
python switchpulse.py --profile sandbox check
python switchpulse.py --profile sandbox render
```

`check` performs configured Grafana/source checks. `render` writes generated
dashboard and rule artifacts under `switchpulse/build/` and does not deploy
them. `baseline` queries configured telemetry and writes a local baseline
configuration. `deploy` writes dashboard/rule changes to the configured Grafana
folder; run it only with explicit authorization and the required Grafana
permissions. The sandbox profile disables the CLI's optional ledger SQL source.
The CLI's incident summary also depends on an enabled, accessible ledger
datasource; it is not available from the Prometheus/Loki-only sandbox profile.
Do not use the CLI deployment command against shared Grafana without approval.

## Security considerations

- Grafana credentials belong only in the backend process environment or the
  ignored local `.env`; never in browser code or built assets.
- The web server binds to loopback by default and has no end-user authentication.
  Keep it local. A hosted deployment would require an authenticated, TLS
  protected server/proxy and appropriate access controls.
- The web API exposes fixed read-only dashboard queries and does not expose a
  transaction initiation endpoint.
- Do not share or commit `.env` files, Postman secrets, signing keys, real
  identifiers, or unredacted logs. Sanitize screenshots and evidence.
- The local Compose Grafana configuration contains credential variables and
  must be supplied with private local settings; never use real secrets as
  defaults.
- Before public submission, review all tracked files, especially supplied
  access material and Postman environment exports, for credentials and personal
  data.

## Known telemetry limitations

The current custom web app deliberately shows **NO DATA** for:

- Completed, failed, and pending transfer totals; transaction success/failure
  rates; authoritative last-transfer state; full transfer detail and
  payer-to-payee failure corridors.
- General active/inactive participant status, participant liquidity and
  utilisation, and reserved-transfer state.
- Complete callback event history and end-to-end transfer latency.

To implement these reliably, the hub needs a complete timestamped terminal
transfer outcome signal (with transfer ID and outcome), structured state
transitions, payer/payee role identifiers where corridor reporting is required,
end-to-end duration telemetry, and periodic participant position/limit
snapshots. Reserved-transfer monitoring additionally needs current state and
state-transition timestamps. A facilitator or service owner must provide or
approve instrumentation and source permissions.

Other limits:

- The web dashboard reads current Grafana alert state; it does not create alert
  rules, notification policies, or contact points.
- A Grafana Viewer token may be insufficient for alert reads or even data-source
  queries, depending on the instance's authorization setup.
- No local or public live-data result is claimed by this repository build. A
  logged-in Grafana browser session is not automatically available to the local
  backend.
- Service-to-flow mappings labelled `assumed` require confirmation from service
  owners. Replica readiness is not application-level transaction health.
- Log matches are incomplete and may not include a transfer ID or outcome.
- The optional participant-watch exporter is present in `extras/`, but its
  collector has not been validated against live sandbox credentials.

See [the 45-panel data audit](switchpulse/docs/DASHBOARD_NO_DATA_AUDIT.md),
[architecture notes](switchpulse/docs/ARCHITECTURE.md),
[Grafana guide](switchpulse/docs/GRAFANA.md), and
[runbook](switchpulse/docs/RUNBOOK.md) for additional detail. Some older CLI
documents describe optional SQL-backed features; those are not used by the
current web API or sandbox profile.

## Deployment status

The repository contains no verified production deployment manifest, CI/CD
pipeline, or dedicated hackathon-host deployment for the custom web app. The
Python API and Vite development server are local tools.

`switchpulse/local/docker-compose.yml` is an optional local Grafana setup. It
binds Grafana to `127.0.0.1:3000`; an optional `own-prometheus` profile binds
Prometheus to `127.0.0.1:9090`. That Compose file does not run the SwitchPulse
web API or Loki. The Prometheus scrape targets are placeholders, and the local
Grafana provisioning also expects Prometheus and MySQL settings. It is not a
ready-to-deploy production stack or proof of sandbox connectivity.

For any future hosted deployment, first obtain an approved hosting target and
server-side Grafana credentials; add authentication, TLS, secret management,
logging, health checks, and an operational deployment procedure before exposing
the app.

## Future improvements

- Obtain approved, least-privilege server-side Grafana query access and verify
  every configured query against the live sources.
- Instrument complete transfer outcomes, participant-role identifiers,
  end-to-end latency, and reserved-state transitions.
- Add approved participant position/limit snapshots for liquidity monitoring.
- Validate service-to-flow relationships with service owners and distributed
  tracing rather than assumptions.
- Verify alert-read permissions and the lifecycle of the rules/notifications
  shown in Grafana.
- Add deployment automation and secure hosted access only after a target and
  security model are approved.
- Resolve the admin-exporter test failure and keep automated test results
  current.

## Team and project information

- **Project:** SwitchPulse — Hub Operations & Observability.
- **Hackathon track:** Mojaloop Hackathon Track 3.
- **Participant label:** Team 2 appears in the sandbox configuration; the
  configured DFSP identifiers are `team2` and `wallet2`.
- **Team member names:** Not available in the repository evidence reviewed for
  this documentation; none are invented here.

## Related documentation

- [Jury presentation guide and speaking script](JURY_PRESENTATION.md)
- [Application-specific README](switchpulse/README.md)
- [Dashboard no-data audit](switchpulse/docs/DASHBOARD_NO_DATA_AUDIT.md)
- [Architecture](switchpulse/docs/ARCHITECTURE.md)
- [Grafana guide](switchpulse/docs/GRAFANA.md)
- [Testing guide](switchpulse/docs/TESTING.md)
- [Service runbook](switchpulse/docs/RUNBOOK.md)
