# SwitchPulse sandbox panel data map

> **Historical snapshot:** this map predates the Prometheus + Loki-only dashboard
> revision and still documents the earlier SQL-backed panel design. The current
> 45-panel implementation, actual Loki queries, and missing instrumentation are
> audited in [DASHBOARD_NO_DATA_AUDIT.md](DASHBOARD_NO_DATA_AUDIT.md). No MySQL
> datasource or SQL query is used by the current dashboard.

This map describes the dashboard rendered by `config/sandbox.yaml`. Live facts are
from the read-only Team 2 Grafana checks already completed. The Prometheus UID is
`3bf3714b-080d-41f7-9420-a94167b41236`; the existing Grafana folder is
`hackathon-team2` (`dg69bzj32mnswb`). No MySQL data source is configured.

The earlier browser `401` was resolved after sign-in, and read-only sandbox checks
resumed. The newly generated Challenge 3 expressions have been syntax-tested locally;
they have not yet been executed against Grafana or confirmed in a deployed dashboard.

## Sandbox dashboard panels

| Row | Panel | Visualization | Data source | Metric(s) / tables | Labels | Event | Status | Suggested fix |
|---|---|---|---|---|---|---|---|---|
| Status now — last 5 minutes | Header and baseline guidance | text | none | none | none | Monitoring health | **WORKS** | Static explanatory markdown. |
| Status now — last 5 minutes | p95 transfer time — prepare leg | stat | Prometheus | `moja_ml_tx_transfer_prepare_bucket` | `success="true"`, `le` | Latency | **WORKS** | Per-leg histogram is present. |
| Status now — last 5 minutes | p95 transfer time — fulfil leg | stat | Prometheus | `moja_ml_tx_transfer_fulfil_bucket` | `success="true"`, `le` | Latency | **WORKS** | Per-leg histogram is present. |
| Status now — last 5 minutes | Latency samples (prepare leg) | stat | Prometheus | `moja_ml_tx_transfer_prepare_count` | `success="true"` | Monitoring health / latency coverage | **WORKS** | Used by the blind check; no end-to-end transfer metric is assumed. |
| Status now — last 5 minutes | Transfers processed (prepare leg) | timeseries | Prometheus | `moja_ml_tx_transfer_prepare_count` | none | Transfer volume | **WORKS** | Uses prepare-leg transfer rate, not generic request volume. |
| Needs central-ledger database (requested from facilitators) | Central-ledger panels and alerts | text (inside collapsed row) | none | Planned: `transferStateChange`, `transfer`, `transferParticipant`, `transferError`, `participant`, `participantPosition`, `participantLimit` | Ledger state, participant and error fields | Failure rate, counts, corridors, error diagnosis, affected transfers, last activity, durations, liquidity, stuck transfers | **NEEDS MYSQL** | Ask facilitators for a read-only `central_ledger` MySQL data source and the required table grants. No SQL panels or SQL alert rules are emitted while disabled. |
| Incidents | Active SwitchPulse alerts | alertlist | Grafana alerts | Provisioned SwitchPulse alert rules | `team="team2"` | Monitoring health / incident | **NO DATA YET** | Rules have not been deployed to the Team 2 folder. |
| Incidents | Incident and recovery history | annolist | Grafana annotations | Dashboard alert-state annotations | Dashboard/time range | Incident / recovery history | **NO DATA YET** | Populates after alert rules are deployed and change state. |
| Event 1 — Transaction failure rate | Hub processing errors by phase | timeseries | Prometheus | `moja_als_ing_getPartiesByTypeAndID_count`, `moja_ml_tx_transfer_prepare_count`, `moja_ml_tx_transfer_fulfil_count` | `success="false"`; generated `phase` | Hub processing errors | **NO DATA YET** | Metrics are configured, but the retained live observation did not find error-labelled samples. Business rejection codes from logs are not inferred from this metric. |
| Event 2 — Transaction latency | Transfer time by leg vs baseline and threshold | timeseries | Prometheus | Prepare and fulfil `_bucket` histograms | `success="true"`, `le`, generated `leg` | Latency | **WORKS** | Shows p95 and p50 by leg with separate threshold series; baseline series appears after a baseline is captured. |
| Event 2 — Transaction latency | Slowdown by phase (× its own baseline) | text until baseline exists | none, then Prometheus | Configured phase `_sum` / `_count` metrics | Generated `phase` | Latency diagnosis | **NO DATA YET** | Capture a baseline from representative normal traffic, then rerender. |
| Event 2 — Transaction latency | Time spent per phase | timeseries | Prometheus | `moja_als_ing_getPartiesByTypeAndID_{sum,count}`, `moja_ml_tx_transfer_prepare_{sum,count}`, `moja_ml_tx_transfer_fulfil_{sum,count}` | Generated `phase` | Latency diagnosis | **WORKS** | Each average divides by a positive count rate, so an empty window yields no value instead of NaN. |
| Event 2 — Transaction latency | DFSP response time to hub callbacks | timeseries | Prometheus | `moja_ml_notification_event_delivery_{sum,count}` | `dest`; minimum 10 attempts | DFSP responsiveness / latency | **NO DATA YET** | Requires at least 10 attempts and positive count rate within the 2-minute window. |
| Challenge 2: Participant watch | Callback failure rate by DFSP | timeseries | Prometheus | `moja_ml_notification_event_delivery_count` | `dest`, `success`; minimum 10 attempts | DFSP callback failures | **NO DATA YET** | Requires at least 10 attempts in the 5-minute window. Missing failure series is treated as zero only when total attempts exist; zero traffic is suppressed. |
| Challenge 2: Participant watch | Participant responsiveness status | table | Prometheus | `moja_ml_notification_event_delivery_count` | `dest`, `success`, generated `status` | DFSP not responding | **WORKS** | Displays `Responding`, `Not responding`, or `NO TRAFFIC`; status is based on attempts and the configured failure threshold. |
| Challenge 3: Service impact and diagnostics | Discovery flow status | stat | Prometheus | `kube_deployment_status_replicas_available`, `kube_deployment_spec_replicas`, restart metrics | `namespace`, `deployment`, generated `flow` | Discovery service health | **UNKNOWN** | Kube-state metrics were observed live, but this generated flow query has not been run in Grafana. |
| Challenge 3: Service impact and diagnostics | Agreement flow status | stat | Prometheus | `kube_deployment_status_replicas_available`, `kube_deployment_spec_replicas`, restart metrics | `namespace`, `deployment`, generated `flow` | Agreement service health | **UNKNOWN** | Kube-state metrics were observed live, but this generated flow query has not been run in Grafana. |
| Challenge 3: Service impact and diagnostics | Transfer flow status | stat | Prometheus | deployment and StatefulSet replica metrics, restart metrics | `namespace`, `deployment` / `statefulset`, generated `flow` | Transfer service health | **UNKNOWN** | Kube-state metrics were observed live, but this generated flow query has not been run in Grafana. |
| Challenge 3: Service impact and diagnostics | Settlement flow status | stat | Prometheus | deployment and StatefulSet replica metrics, restart metrics | `namespace`, `deployment` / `statefulset`, generated `flow` | Settlement service health | **UNKNOWN** | Kube-state metrics were observed live, but this generated flow query has not been run in Grafana. |
| Challenge 3: Service impact and diagnostics | Component health by flow | table | Prometheus | `kube_deployment_status_replicas_available`, `kube_deployment_spec_replicas`, `kube_statefulset_status_replicas_ready`, `kube_statefulset_replicas`, `kube_pod_container_status_restarts_total` | `namespace`, `deployment` / `statefulset`, `component_flow`, `status` | Service down, degraded, restarting, monitoring health | **UNKNOWN** | The metric families and component series were observed; run the generated joins in Grafana to confirm table rendering. |
| Challenge 3: Service impact and diagnostics | Service-to-flow map (configuration) | text | none | `service_impact.components` config | configured flows, `mapping_status`, `expected` | Service impact scope | **WORKS** | Static config view only; `assumed` relationships are explicitly not a live call graph. |
| Challenge 3: Service impact and diagnostics | Latency breakdown by phase (seconds) | timeseries | Prometheus | Configured phase `_sum` / `_count` metrics | generated `phase` | Latency diagnosis | **UNKNOWN** | Phase metric names are verified; the new panel has not been run live. |
| Challenge 3: Service impact and diagnostics | Callback latency by DFSP | timeseries | Prometheus | `moja_ml_notification_event_delivery_{sum,count}` | `dest`; minimum attempt gate | DFSP responsiveness / latency | **NO DATA YET** | The retained panel check found no recent samples; no fresh query was run for this generated panel. |
| Challenge 3: Service impact and diagnostics | Istio service request p95 | timeseries | Prometheus | `istio_request_duration_milliseconds_bucket` | `destination_workload_namespace`, `destination_workload`, `le` | Service latency | **UNKNOWN** | Metric and selected workloads were observed in prior read-only checks; generated query has not been run live. |
| Challenge 3: Service impact and diagnostics | Istio service 5xx rate | timeseries | Prometheus | `istio_requests_total` | `destination_workload_namespace`, `destination_workload`, `response_code` | Service errors | **UNKNOWN** | Metric exists; no 5xx values were observed in the retained sample. The generated query has not been run live. |
| Challenge 3: Service impact and diagnostics | Probable sources by slowdown ratio | table or text until baseline | Prometheus / none | configured phase metrics, callback delivery metrics, Istio request histogram | `phase`, `dest`, `destination_workload`, `component`, `status` | Latency diagnosis | **NO DATA YET** | Capture a baseline first; this panel also awaits live query verification. |

### PromQL used by the sandbox panels

The renderer builds one query per configured latency leg. The stat panel p95
queries use the configured five-minute window; the latency chart uses two minutes:

```promql
histogram_quantile(0.95, sum by (le)(rate(moja_ml_tx_transfer_prepare_bucket{success="true"}[5m])))
histogram_quantile(0.95, sum by (le)(rate(moja_ml_tx_transfer_fulfil_bucket{success="true"}[5m])))
sum(increase(moja_ml_tx_transfer_prepare_count{success="true"}[5m]))
sum(rate(moja_ml_tx_transfer_prepare_count[1m]))
```

The chart adds the p50 for each leg, plus a separate configured threshold series
labelled `leg="prepare"` or `leg="fulfil"`. The thresholds are not metric names.

Phase averages guard the denominator; phase errors are shown only for explicit
`success="false"` samples:

```promql
sum(rate(moja_als_ing_getPartiesByTypeAndID_sum[2m])) / (sum(rate(moja_als_ing_getPartiesByTypeAndID_count[2m])) > 0)
sum(rate(moja_ml_tx_transfer_prepare_sum[2m])) / (sum(rate(moja_ml_tx_transfer_prepare_count[2m])) > 0)
sum(rate(moja_ml_tx_transfer_fulfil_sum[2m])) / (sum(rate(moja_ml_tx_transfer_fulfil_count[2m])) > 0)
```

Callback failure and status panels calculate the rate only when the total count is
positive. The failure-rate panel also requires at least 10 attempts. The status
table emits `NO TRAFFIC` for a known destination with no attempts in the window.

### Status counts

Counts are over the 26 non-row panels above.

| Status | Count |
|---|---:|
| WORKS | 9 |
| FIX NAME | 0 |
| NEEDS MYSQL | 1 |
| NEEDS ADMIN API | 0 |
| NO DATA YET | 8 |
| UNKNOWN | 8 |
| **Total** | **26** |

## Read-only sandbox checks

### A. Kubernetes deployments and restarts

For `namespace="mojaloop"`, kube-state-metrics reported 29 deployments. Values below
are `available/spec` replicas. The requested core services are present except the
position handler, which is scaled to zero.

| Deployment | Available/spec |
|---|---:|
| `reporting-aggregator-svc` | 1/1 |
| `moja-ml-api-adapter-service` | 1/1 |
| `mojaloop-kafka-entity-operator` | 1/1 |
| `moja-als-msisdn-oracle` | 1/1 |
| `moja-account-lookup-service` | 1/1 |
| `moja-quoting-service` | 1/1 |
| `moja-quoting-service-handler` | 1/1 |
| `moja-transaction-requests-service` | 1/1 |
| `moja-ml-testing-toolkit-frontend` | 1/1 |
| `merchant-registry-acquirer-frontend-deployment` | 1/1 |
| `moja-centralledger-service` | 1/1 |
| `moja-centralledger-handler-admin-transfer` | 1/1 |
| `moja-handler-pos-batch` | 1/1 |
| `moja-centralsettlement-handler-deferredsettlement` | 1/1 |
| `merchant-registry-acquirer-backend-deployment` | 1/1 |
| `moja-account-lookup-service-admin` | 1/1 |
| `moja-centralledger-handler-timeout` | 1/1 |
| `moja-ml-api-adapter-handler-notification` | 1/1 |
| `mojaloop-kafka-cruise-control` | 1/1 |
| `moja-simulator` | 1/1 |
| `merchant-registry-registry-oracle-deployment` | 1/1 |
| `moja-centralledger-handler-transfer-fulfil` | 1/1 |
| `moja-centralledger-handler-transfer-prepare` | 1/1 |
| `moja-centralledger-handler-transfer-get` | 1/1 |
| `moja-centralsettlement-service` | 1/1 |
| `moja-centralledger-handler-transfer-position` | 0/0 |
| `moja-centralsettlement-handler-rules` | 1/1 |
| `mfi-account-oracle` | 1/1 |
| `mojaloop-kafka-kafka-exporter` | 1/1 |

The previously run restart query was filtered to relevant workload pod-name
patterns. It returned 25 container series, all with restart count `0`. The
per-container label rows were not retained, and this was not an exhaustive query
over every container in the namespace; therefore no complete per-container
inventory is claimed here.

### B. Loki recent error matches (retained read-only observations)

The selected streams were previously queried as `centralledger-handler-transfer-prepare`,
`centralledger-handler-transfer-fulfil`, and
`ml-api-adapter-handler-notification`. These redacted patterns are retained from the
earlier read-only check and were **not independently re-verified during this
implementation phase**. They are not used in the Challenge 3 dashboard or alerts.
Transfer IDs, participants, trace IDs, addresses, and any potentially sensitive
values are omitted.

| Service | Five recent matching lines (redacted) | Parseable error code? | Parseable transfer ID? |
|---|---|---|---|
| `centralledger-handler-transfer-prepare` | 1. `Connection Error: [details redacted]`<br>2–5. `[error message redacted] errorCode=3100 transferId=[REDACTED]` | Yes: `3100` | Yes, redacted |
| `centralledger-handler-transfer-fulfil` | 1–5. `Connection Error: [details redacted] server closed the connection` | No | No |
| `ml-api-adapter-handler-notification` | 1–5. `PUT /transfers/[REDACTED]/error ... HTTP 200` | No | Yes, redacted path component |

Loki exposes the labels `__stream_shard__`, `app`, `component`, `connector`,
`container`, `instance`, `job`, `namespace`, `node_name`, `pod`, and
`service_name`. The relevant `app`/`service_name` values were the three service
names above.
