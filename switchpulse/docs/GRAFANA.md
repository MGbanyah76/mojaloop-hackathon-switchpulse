# SwitchPulse in Grafana

## Data sources (provided by the facilitators)

| Data source | Required | Notes |
|---|---|---|
| Prometheus | yes | Sandbox UID `3bf3714b-080d-41f7-9420-a94167b41236`. Verified histogram metrics cover prepare, fulfil, account lookup and notification callbacks. |
| MySQL `central_ledger` | optional | Not configured in the sandbox. When available, use a **read-only** account; SwitchPulse SQL is SELECT-only. Ledger panels/rules remain disabled until `ledger_db.enabled: true`. |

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
3. Alerting → Alert rules → New alert rule, once per rule listed in the CLI output/JSON. Copy the query (`data[0].model.expr` or `.rawSql`), threshold (`data[2]`), pending period (`for`), labels, annotations and no-data behavior.
4. Keep notification policies unchanged. Sandbox rules use the default policy.

## Panels

**Status now**
| Panel | Reads |
|---|---|
| Baseline header | when the baseline was measured, its values, the active thresholds |
| Failure rate | failed / finished transfers, last 5 min; red above the threshold |
| Completed transfers / Failed transfers | counts in the same window, same table, so they add up |
| p95 transfer time — prepare/fulfil leg | successful histogram observations, independently baselined and alerted |
| Latency samples (prepare leg) | sample count used by the monitoring-blind check |
| Last transfer recorded by the hub | shown only when central-ledger SQL is enabled |
| Transfers processed (prepare leg) | `rate(moja_ml_tx_transfer_prepare_count)`; prepare-leg volume, not generic requests |
| Needs central-ledger database… | one collapsed placeholder row when SQL monitoring is disabled |

**Incidents**: active SwitchPulse alerts for this team, and the history of firing and resolved alerts in the time range. Alert state changes are also drawn as markers on the linked panels.

**Event 1 — Transaction failure rate**
| Panel | Use |
|---|---|
| Completed and failed transfers per minute | the shape of the incident |
| Failure rate per minute vs baseline and threshold | dashed lines: baseline (grey), alert threshold (red) |
| Failure rate by corridor | which payer → payee pair is failing |
| Failures by error code | why (4001 liquidity, 5xxx payee errors, 3303 expired, …) |
| Hub processing errors by phase | only the optional configured phases are shown |
| Affected transactions | transfer IDs for the ticket; filter by participant |

**Event 2 — Transaction latency**
| Panel | Use |
|---|---|
| Transfer time by leg vs baseline and threshold | prepare and fulfil p50/p95, separate per-leg baselines and alert lines |
| Slowdown by phase (× its own baseline) | rendered only for configured phases with a captured baseline |
| Time spent per phase | rendered only for configured phases |
| DFSP response time to hub callbacks | by `dest`; averages are gated by minimum attempts |
| Transfer duration by corridor | optional ledger cross-check, whole seconds |

## Challenge 2: Participant Watch panels

The dashboard's **Challenge 2: Participant watch** row contains:

- callback failure rate and callback timing by destination, with a minimum-attempt gate;
- `Responding`, `Not responding` and `NO TRAFFIC` destination status;
- central-ledger liquidity, stuck-transfer and affected-transfer views only when MySQL is enabled.

The participant selector is reused by the affected-transfer panel and Challenge 2 alert links.

## Challenge 3: service impact and diagnostics

The generated row includes four flow-status stat tiles, a component health table, a
configuration-derived service-to-flow matrix, phase/callback latency, verified Istio
service p95 and 5xx panels, and a probable-source table once baselines are available.
The component table joins state, available/desired replicas and 10-minute restart
increases by the `component_flow` label. Loki error counts are intentionally not
rendered until the service-specific query is re-verified.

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

The baseline measures each configured latency leg separately during a normal-load window (default 20 minutes; at least `min_latency_samples_per_leg` samples per leg). Failure baselines and participant ledger snapshots are recorded only when central-ledger SQL is enabled. Thresholds are set at:

- failure rate: max(minimum %, baseline % + margin)
- latency: max(minimum seconds, that leg's baseline p95 × factor)
- phases and DFSPs: × factor of their own baseline
- verified Istio workloads: p95 × factor of that workload's own baseline

Re-measure after any change to the sandbox, the load rate or the participants, then `deploy`.
