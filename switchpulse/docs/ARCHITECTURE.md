# SwitchPulse architecture

## System

```mermaid
flowchart LR
  subgraph Sandbox["Shared Mojaloop sandbox (not modified by SwitchPulse)"]
    PAYER[Payer DFSP<br/>SDK scheme adapter] -->|FSPIOP| HUB
    HUB[Mojaloop hub<br/>ALS · quoting · ml-api-adapter · central-ledger] -->|FSPIOP| PAYEE[Payee DFSP<br/>SDK + simulator]
    HUB -->|/metrics| PROM[(Prometheus)]
    HUB -->|writes| DB[(central_ledger MySQL)]
  end
  subgraph Grafana["Hackathon Grafana"]
    DS1[Prometheus data source] --- PROM
    DS2[MySQL data source<br/>read-only] --- DB
    DASH[SwitchPulse dashboard]
    RULES[SwitchPulse alert rules]
    CP[Contact point]
    DS1 & DS2 --> DASH
    DS1 & DS2 --> RULES --> CP
  end
  CP -->|webhook / email / Slack| SUPPORT[Operations support channel]
  CLI[switchpulse.py<br/>check · baseline · deploy · incident] -->|Grafana HTTP API| Grafana
  CFG[config/switchpulse.yaml<br/>+ baseline.yaml] --> CLI
  LOAD[tools/loadgen.py] -->|POST /transfers| PAYER
  DELAY[tools/delay_proxy.py<br/>Test B only] -.->|in front of own payee backend| PAYEE
```

SwitchPulse adds no service to the sandbox. It reads through Grafana's existing data sources and writes only its own folder, dashboard, contact point and rules (via the Grafana API).

## Participant Watch architecture decision

For Challenge 2, `ledger_db` reads position, reserved position, NDC, settlement accounts and latest transfer state through the existing read-only central-ledger MySQL data source.

The central-ledger admin API collector (`extras/participant-watch/hub-exporter`) is the **admin_api** option. It publishes position, reserved, settlement cover, effective limit, utilisation and rising-position forecast metrics. Set `SWITCHPULSE_ADMIN_API_URL` and, when required, `SWITCHPULSE_ADMIN_API_TOKEN`; Prometheus must scrape the exporter. When the URL is configured, `check` compares read-only API values against ledger values. In `admin_api` mode it also verifies the expected exporter metric names and `hub_admin_api_up`.

The ledger source provides a current snapshot, not historical positions. Utilisation history and time-to-limit forecasting are therefore only available with the admin API exporter. An unavailable source is displayed as `NO DATA` and is not considered healthy.

## Data flow

1. **Collection** — Mojaloop services already expose Prometheus metrics, and central-ledger already records every transfer state change in MySQL. SwitchPulse uses both as they are.
2. **Baseline** — `switchpulse.py baseline` queries both sources through Grafana's `/api/ds/query` for a normal-load window and writes `config/baseline.yaml` (window, sample counts, values).
3. **Render** — the dashboard and rules are generated from the config and baseline. Thresholds are computed once, written into the rules as numbers and shown on the dashboard.
4. **Detection** — Grafana evaluates the rules every 30 s. A rule must stay above its threshold for `pending_for` (default 1 min) before it fires.
5. **Notification** — each rule routes directly to the team's contact point (`notification_settings.receiver`), so the shared notification-policy tree is not modified. Grafana sends a RESOLVED message when the condition clears.
6. **Investigation** — the alert links to the dashboard panel; `switchpulse.py incident` produces a ticket with affected transfer IDs.

## Metrics and why each source is used

| Measurement | Source | Why |
|---|---|---|
| Failure rate | `transferStateChange`: transfers whose final state in the window is `COMMITTED` vs `ABORTED_REJECTED`, `ABORTED_ERROR`, `EXPIRED_PREPARED`, `EXPIRED_RESERVED`, `FAILED`, `INVALID`; counted with `COUNT(DISTINCT transferId)` | Mojaloop's Prometheus `success` label is only false on hub processing exceptions; business failures (4001 liquidity, payee rejections, expiries) are recorded as successes there. Successful and failed counts from the same table are directly comparable. |
| Affected transfers, participants, error codes | `transfer`, `transferParticipant` (PAYER_DFSP / PAYEE_DFSP), `participant`, `transferError` (joined on `transferId`) | Only the ledger has transfer IDs and both participants. |
| End-to-end latency | `<transfer_e2e>_bucket{success="true"}` (ml-api-adapter, seconds) | Histogram of prepare → fulfil-notification time. |
| Probable source | `_sum/_count` of the phase histograms: party lookup (ALS), quote (quoting-service), prepare and fulfil legs (ml-api-adapter), position (central-ledger) | Each phase compared with its own baseline. |
| Slow participant | `<callback_delivery>{dest=...}` | The only Prometheus metric that carries a DFSP label. |
| Latency cross-check | ledger: `RECEIVED_PREPARE` → `COMMITTED` per transfer | Per corridor, but whole-second resolution. |

### Known limits

- Mojaloop's default histogram buckets are 0.01, 0.05, 0.1, 0.5, 1, 2, 5 s. Percentiles are interpolated between buckets and cap at 5 s.
- Metric names vary with the Mojaloop version (prefix `moja_`, `moja_ml_`, `moja_cl_` …). They are configuration, verified by `check`.
- A transfer that never reaches a final state shows as failed only when it expires (`EXPIRED_*`), after its expiry time.
- Ledger timestamps have one-second resolution.

## Alert rules

| Rule | Condition (defaults) | Scope in the message |
|---|---|---|
| Failure rate above threshold | ledger failure % over 5 min > max(5 %, baseline + 5), ≥ 10 finished transfers, for 1 min | value, threshold, baseline, link to affected transfers |
| Failing payment corridor | same, per payer → payee, ≥ 5 finished | payer and payee |
| Latency above threshold | p95 over 5 min > max(0.5 s, baseline × 2), for 1 min | value, threshold, baseline |
| Phase slower than baseline* | phase average / its baseline > 2 and > 0.05 s | the phase = probable source |
| Slow participant (DFSP)* | callback time to a DFSP / baseline > 2 and > 0.05 s | the DFSP |
| Monitoring blind (ledger) | no finished transfers for 10 min; also fires on no data | data source / traffic problem |
| Monitoring blind (metrics) | no latency samples for 10 min; also fires on no data | metric name / scrape problem |

\* created only after a baseline exists.

The threshold rules treat "no data" as OK, and the two blind rules report it. This avoids duplicate alerts while making sure silence is never mistaken for health. NaN values are dropped before comparison.
