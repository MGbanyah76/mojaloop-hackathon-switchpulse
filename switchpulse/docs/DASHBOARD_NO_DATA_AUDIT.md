# SwitchPulse Prometheus + Loki dashboard audit

## Scope and evidence

This audit maps all 45 panels from the original `grafana/switchpulse-dashboard.json`
to the Prometheus/Loki-only dashboard. The source copy is preserved as
`grafana/switchpulse-dashboard.json.original.bak`. The shared sandbox Prometheus UID
is `3bf3714b-080d-41f7-9420-a94167b41236`; the Loki UID is
`f3441de4-7e0b-4f52-86ed-72aea6d45577`, recorded in `tools/verify_step0.py`.

The retained Grafana observations confirm Mojaloop latency/callback metrics, kube
state metrics, Istio metrics, Loki's `namespace` and `service_name` labels, and
specific error log formats. They do not establish complete transfer outcomes,
participant position history, or every failure log. No shared Grafana query was
run during this revision; panels remain explicitly partial or blocked where sample
coverage is not evidenced. No data or transaction records are synthesized.

## Original 45-panel audit

| ID | Original panel | Prometheus/Loki implementation | Status and remaining gap |
|---:|---|---|---|
| 1 | Status now — last 5 minutes | Grafana row | Preserved. |
| 2 | Header / baseline guidance | Static dashboard text | Preserved. |
| 3 | Failure rate | Explicit telemetry-gap card | **Blocked:** no complete terminal transaction outcome counter/event. Instrument final outcome and event time once per transfer. |
| 4 | Completed transfers | Explicit telemetry-gap card | **Blocked:** no verified committed-transfer counter or complete terminal-state event stream. |
| 5 | Failed transfers | Explicit telemetry-gap card | **Blocked:** `success="false"` is not a business failure outcome; no complete failed-transfer counter/event exists. |
| 6 | p95 transfer time — prepare leg | Prometheus `moja_ml_tx_transfer_prepare_bucket` | Metric family is documented as observed; actual value requires recent successful samples. |
| 7 | p95 transfer time — fulfil leg | Prometheus `moja_ml_tx_transfer_fulfil_bucket` | Metric family is documented as observed; actual value requires recent successful samples. |
| 8 | Latency samples (prepare leg) | Prometheus `moja_ml_tx_transfer_prepare_count` | Metric family is documented as observed; depends on successful observations in the range. |
| 9 | Last transfer recorded by the hub | Explicit telemetry-gap card | **Blocked:** no complete per-transfer terminal event to establish the last recorded transfer. |
| 10 | Transfers processed (prepare leg) | Prometheus rate of `moja_ml_tx_transfer_prepare_count` | Prepare-leg activity only; not a count of completed end-to-end transfers. |
| 11 | Incidents | Grafana row | Preserved. |
| 12 | Active SwitchPulse alerts | Grafana alert list | **Awaiting deployment:** alert rules must be provisioned in the shared Grafana folder. |
| 13 | Incident and recovery history | Grafana annotations | **Awaiting events:** requires alert state changes in the selected time range. |
| 14 | Event 1 — Transaction failure rate | Grafana row | Preserved. |
| 15 | Completed and failed transfers per minute | Explicit telemetry-gap card | **Blocked:** instrument terminal outcome and event time; do not treat service errors as failed transfers. |
| 16 | Failure rate per minute vs baseline and threshold | Explicit telemetry-gap card | **Blocked:** requires complete terminal outcome counts; baseline cannot replace missing outcomes. |
| 17 | Failure rate by corridor (payer → payee) | Explicit telemetry-gap card | **Blocked:** terminal outcome telemetry must include payer and payee identifiers. |
| 18 | Failures by error code | Loki logs from observed transfer-prepare service, parsing actual `errorCode=<digits>` | **Partial:** shows observed coded log lines only, not a complete business-failure count. |
| 19 | Hub processing errors by phase | Loki count of matching error/fail/reject lines grouped by observed `service_name` | **Partial diagnostic:** title clarifies grouping is by service, not phase or transaction outcome; log patterns are not a complete error counter. |
| 20 | Affected transactions (failed) | Loki transfer-prepare/fulfil error log lines; extracts `transferId` only where present | **Partial:** not a complete affected-transfer list; logs do not establish payer, payee, amount, or final state. |
| 21 | Event 2 — Transaction latency | Grafana row | Preserved. |
| 22 | Transfer time by leg vs baseline and threshold | Prometheus prepare/fulfil successful histograms | Working when samples exist; separate leg latency, not end-to-end duration. |
| 23 | Slowdown by phase (× its own baseline) | Static guidance until a real baseline is captured | **Awaiting baseline:** requires representative normal-load samples. |
| 24 | Time spent per phase | Prometheus configured phase `_sum` / `_count` families | Metric families are configured/observed; needs phase samples in range. |
| 25 | DFSP response time to hub callbacks | Prometheus `moja_ml_notification_event_delivery_{sum,count}`, grouped by `dest` | Needs recent callback attempts and the existing minimum-attempt threshold. |
| 26 | Transfer duration by corridor (ledger, 1-second resolution) | Explicit telemetry-gap card | **Blocked:** existing histograms are per leg and have no corridor labels. Add end-to-end duration telemetry with payer/payee dimensions. |
| 27 | Challenge 2: Participant watch | Grafana row | Preserved. |
| 28 | Participant liquidity table | Explicit telemetry-gap card | **Blocked:** no verified position/reserved/NDC/settlement Prometheus series is scraped. Instrument or scrape a real participant-admin exporter. |
| 29 | Participant utilisation % over time | Explicit telemetry-gap card | **Blocked:** requires periodic participant/currency position and limit snapshots; callback metrics are not a liquidity substitute. |
| 30 | Callback failure rate by DFSP | Prometheus callback `_count` by `dest` and `success` | Working when enough real callback attempts exist; threshold gate is retained. |
| 31 | Participant responsiveness status | Prometheus callback `_count` by `dest` and `success` | Working for observed destinations; represents callback responsiveness, not general participant health. |
| 32 | Stuck reserved transfers per payee | Explicit telemetry-gap card | **Blocked:** requires current transfer state plus timestamped state transitions to calculate RESERVED age. |
| 33 | Affected transfers for selected participant | Explicit telemetry-gap card | **Blocked:** requires transfer-level records with `transferId`, participant ID/role, final state, and timestamp. |
| 34 | Challenge 3: Service impact and diagnostics | Grafana row | Preserved. |
| 35 | Discovery flow status | Prometheus kube-state-metrics replica series | Metric families/series were observed; generated flow query still needs live rendering verification. |
| 36 | Agreement flow status | Prometheus kube-state-metrics replica series | Metric families/series were observed; generated flow query still needs live rendering verification. |
| 37 | Transfer flow status | Prometheus kube-state-metrics replica series | Metric families/series were observed; generated flow query still needs live rendering verification. |
| 38 | Settlement flow status | Prometheus kube-state-metrics replica series | Metric families/series were observed; generated flow query still needs live rendering verification. |
| 39 | Component health by flow | Prometheus kube-state-metrics and restart series | Metric families/series were observed; Grafana join/rendering needs live verification. Missing telemetry remains NO DATA. |
| 40 | Service-to-flow map (configuration) | Static configured component/flow mapping | Working as a proposal; `assumed` mappings are not live traffic evidence. |
| 41 | Latency breakdown by phase (seconds) | Prometheus configured phase `_sum` / `_count` families | Needs live phase samples in the selected range. |
| 42 | Callback latency by DFSP | Prometheus callback `_sum` / `_count`, grouped by `dest` | Needs recent callbacks and minimum-attempt threshold. |
| 43 | Istio service request p95 | Prometheus `istio_request_duration_milliseconds_bucket` | Metric/workload series were previously observed; current query output needs live verification and traffic. |
| 44 | Istio service 5xx rate | Prometheus `istio_requests_total` by destination and response code | Metric family was observed; returns a rate only with request traffic. It is not a Mojaloop transaction failure rate. |
| 45 | Probable sources by slowdown ratio | Static guidance until real baselines/traffic exist | **Awaiting baseline and current samples:** no ranking is fabricated. |

## Prometheus metrics used

Only metric families already listed in the repository's sandbox evidence/config are
queried:

- Mojaloop latency: `moja_ml_tx_transfer_prepare_bucket`,
  `moja_ml_tx_transfer_fulfil_bucket`; successful observations use
  `success="true"` and histogram `le` buckets.
- Mojaloop request/sample counts: `moja_ml_tx_transfer_prepare_count`.
- Configured phase latency: `moja_als_ing_getPartiesByTypeAndID_{sum,count}`,
  `moja_ml_tx_transfer_prepare_{sum,count}`, and
  `moja_ml_tx_transfer_fulfil_{sum,count}`.
- DFSP callback behavior: `moja_ml_notification_event_delivery_{sum,count}`,
  with observed `dest` and `success` labels.
- Kubernetes service state: `kube_deployment_status_replicas_available`,
  `kube_deployment_spec_replicas`, `kube_statefulset_status_replicas_ready`,
  `kube_statefulset_replicas`, `kube_pod_container_status_restarts_total`,
  `kube_pod_owner`, and `kube_replicaset_owner`.
- Istio service behavior: `istio_request_duration_milliseconds_bucket` and
  `istio_requests_total` with destination workload and response-code labels.

No Prometheus terminal transfer outcome, corridor, stuck-state, or participant
liquidity series is claimed to exist. Envoy metrics are not substituted for
transaction metrics.

## Loki log queries used

Datasource UID is the observed sandbox UID above. Queries use the observed
`namespace="mojaloop"` and `service_name` streams. The logs are partial diagnostics,
not an authoritative transaction ledger.

**Observed error codes:**

```logql
{namespace="mojaloop", service_name="centralledger-handler-transfer-prepare"}
|~ "errorCode=[0-9]+"
| regexp "errorCode=(?P<errorCode>[0-9]+)"
```

**Observed transfer service error lines:**

```logql
sum by (service_name) (
  count_over_time(
    {namespace="mojaloop", service_name=~"centralledger-handler-transfer-prepare|centralledger-handler-transfer-fulfil"}
    |~ "(?i)(error|fail|reject)" [1m]
  )
)
```

**Observed transfer error logs with transferId when emitted:**

```logql
{namespace="mojaloop", service_name=~"centralledger-handler-transfer-prepare|centralledger-handler-transfer-fulfil"}
|~ "(?i)(errorCode=[0-9]+|Connection Error)"
| regexp "transferId=(?P<transferId>[^ ]+)"
```

The retained sample includes `errorCode=3100 transferId=...` in transfer-prepare
logs and `Connection Error` in transfer-fulfil logs. Notification logs include a
transfer path and HTTP 200, which is not treated as a failed transfer. No verified
log fields establish payer/payee, amount, final outcome, complete participant
events, or every transaction.

## Missing telemetry to unblock panels

1. Emit a terminal transaction outcome counter/event once per transfer with
   terminal outcome and event timestamp. Include payer/payee dimensions only if
   corridor metrics are required. This unlocks panels 3–5, 15–17, and a complete
   failure-rate alert.
2. Emit a complete structured transfer error/event record with transfer ID,
   final outcome, error code, participant role/ID, amount/currency, and timestamp.
   This is required for complete panels 9, 18, 20, and 33. Current Loki error
   panels intentionally show only observed log evidence.
3. Expose a verified end-to-end duration histogram with corridor dimensions to
   implement panel 26; the existing per-leg histograms cannot provide it.
4. Scrape real participant balance/limit metrics and periodic snapshots to
   implement panels 28–29. Add state-transition timestamps/current state for panel
   32.
5. Capture a representative baseline and generate real traffic for panels 23 and
   45; provision alert rules and wait for alert state changes for panels 12–13.
6. Run read-only queries in Grafana to validate current data availability, the
   generated Loki parsing stages, and Kubernetes table joins. No shared Grafana
   writes or datasource changes are part of this implementation.
