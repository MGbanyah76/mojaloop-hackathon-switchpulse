# SwitchPulse in Grafana

## Data sources (provided by the facilitators)

| Data source | Required | Notes |
|---|---|---|
| Prometheus | yes | Sandbox UID `3bf3714b-080d-41f7-9420-a94167b41236`. Provides observed Mojaloop latency/callback metrics, Kubernetes state, and Istio service metrics. |
| Loki | yes | Sandbox UID `f3441de4-7e0b-4f52-86ed-72aea6d45577`, also recorded in `tools/verify_step0.py`. The dashboard uses only observed `namespace`/`service_name` labels and retained error log formats. |

The sandbox profile targets the existing `hackathon-team2` folder (UID `dg69bzj32mnswb`). SwitchPulse never creates folders or edits data sources.

## Deploying

`python switchpulse.py --profile sandbox deploy` verifies the existing folder and deploys:

- dashboard **SwitchPulse — Hub operations (team2)**, UID `team2-switchpulse`
- alert rules in rule group **switchpulse-team2**, evaluated every 30 s
- no contact point in sandbox mode: `default-policy` omits `notification_settings` and leaves Grafana notification policies unchanged

Authentication supports `GRAFANA_TOKEN` or `GRAFANA_USER` / `GRAFANA_PASSWORD`. The hackathon account has Viewer organization access and Admin on `hackathon-team2`; Grafana may still deny API dashboard/alert writes. A later deploy overwrites generated dashboard/rule changes, so make lasting changes in `config/`.

### Manual import (if API deployment is not allowed)

1. If deployment is refused, the CLI writes `build/dashboard-import.json` and `build/alert-rules.json`.
2. Dashboards → New → Import → upload `build/dashboard-import.json` and select the existing `hackathon-team2` folder.
3. Alerting → Alert rules → New alert rule, once per rule listed in the CLI output/JSON. Copy the PromQL query (`data[0].model.expr`), threshold (`data[2]`), pending period (`for`), labels, annotations and no-data behavior.
4. Keep notification policies unchanged. Sandbox rules use the default policy.

## Panels

The dashboard is Prometheus/Loki-only. It does not configure or query MySQL.

**Status now** includes prepare/fulfil p95, successful prepare samples, and
prepare-leg request rate. Failure rate, completed/failed transaction totals, and
last-transfer activity remain explicit telemetry-gap cards: the current metrics
do not expose complete terminal transaction outcomes.

**Incidents** contains Grafana alert states and annotations; the alert rules must
be provisioned before these panels populate.

**Event 1 — Transaction failure rate** retains the original section. Loki shows
observed transfer error-code logs, transfer-service error-log counts, and
transferId-bearing error lines where present. These are diagnostic samples, not
complete business-failure counts or affected-transfer lists. Transaction outcome
rates, payer/payee corridor failures, and complete affected transfers require
the instrumentation listed in `DASHBOARD_NO_DATA_AUDIT.md`.

**Event 2 — Transaction latency** uses observed Mojaloop prepare/fulfil
histograms, configured phase `_sum`/`_count` metrics, and callback delivery
timings by `dest`. The existing per-leg histograms do not provide end-to-end
duration by corridor.

**Challenge 2: Participant Watch** retains callback failure rate and responsiveness
from the observed callback counter. Participant liquidity, utilisation history,
stuck reserved transfers, and participant-filtered transfer details are shown as
blocked with their missing telemetry identified; callback metrics are not used as
substitutes.

## Challenge 3: service impact and diagnostics

The generated row includes four flow-status stat tiles, a component health table,
a configuration-derived service-to-flow matrix, phase/callback latency, verified
Istio service p95 and 5xx panels, and a probable-source table once baselines are
available. Component health uses observed Kubernetes replica/restart series.
Loki service error counts are grouped by observed service labels and explicitly
represent diagnostic log lines, not transaction outcomes.

The component map is a proposal driven by `service_impact.components`. Names and
metric families come from read-only sandbox checks; `mapping_status: assumed` flags
relationships that still need confirmation from the service owners. The legacy
`moja-centralledger-handler-transfer-position` at 0/0 is configured as `expected:
false`; the running position-batch deployment is monitored but is not claimed to be
its replacement. A missing kube-state-metrics series becomes NO DATA and triggers
the service-health-blind rule.

Challenge 3 rules are generated in `switchpulse-team2` and carry component/flow labels
and a `runbook_url` annotation. The sandbox uses `default-policy`; no contact points
or notification policies are created or changed. See [docs/RUNBOOK.md](RUNBOOK.md)
for read-only first checks. Do not scale or stop a shared service for testing.

## Reading the baseline

The baseline measures each configured latency leg separately during a normal-load
window (default 20 minutes; at least `min_latency_samples_per_leg` samples per leg).
Transaction outcome baselines are unavailable until terminal-outcome telemetry is
instrumented. Thresholds are set at:

- failure rate: max(minimum %, baseline % + margin)
- latency: max(minimum seconds, that leg's baseline p95 × factor)
- phases and DFSPs: × factor of their own baseline
- verified Istio workloads: p95 × factor of that workload's own baseline

Re-measure after any change to the sandbox, the load rate or the participants, then `deploy`.
