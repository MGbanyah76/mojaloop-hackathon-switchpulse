# SwitchPulse in Grafana

## Data sources (provided by the facilitators)

| Data source | Required | Notes |
|---|---|---|
| Prometheus | yes | must scrape ml-api-adapter (service and notification handler), central-ledger handlers, quoting-service, account-lookup-service |
| MySQL `central_ledger` | yes | **read-only** user. SwitchPulse only runs `SELECT` |

Run `python switchpulse.py --profile sandbox check` to list both with their UIDs and paste the UIDs into `config/sandbox.yaml`. SwitchPulse never creates or edits data sources on the shared Grafana.

## Deploying

`python switchpulse.py --profile sandbox deploy` creates or updates, all named after your `team`:

- folder **SwitchPulse (team)**
- dashboard **SwitchPulse — Hub operations (team)**, UID `<team>-switchpulse`
- contact point **switchpulse-support** (address from `ALERT_WEBHOOK_URL` / `ALERT_EMAIL_ADDRESSES` / `ALERT_SLACK_URL`)
- rule group **switchpulse-<team>**, evaluated every 30 s

Everything stays editable in the Grafana UI. A later `deploy` overwrites it with the generated version, so make lasting changes in `config/`.

### Manual import (if API deployment is not allowed)

1. `python switchpulse.py --profile sandbox render`
2. Dashboards → New → Import → upload `build/dashboard.json`.
3. Alerting → Contact points → add one named `switchpulse-support`.
4. Alerting → Alert rules → New rule, once per entry in `build/alert-rules.json`. Copy the query from `data[0].model` (`expr` or `rawSql`), the threshold from `data[2]`, the pending period from `for`, and the labels and annotations. Under notifications, choose the contact point directly.

## Panels

**Status now**
| Panel | Reads |
|---|---|
| Baseline header | when the baseline was measured, its values, the active thresholds |
| Failure rate | failed / finished transfers, last 5 min; red above the threshold |
| Completed transfers / Failed transfers | counts in the same window, same table, so they add up |
| p95 transfer time | successful transfers, last 5 min; red above the threshold |
| Latency samples | 0 or NO DATA = the latency feed is blind |
| Last transfer recorded by the hub | old while load runs = the ledger feed is blind |
| Transfer requests received by the hub | request rate at the hub API |

**Incidents**: active SwitchPulse alerts for this team, and the history of firing and resolved alerts in the time range. Alert state changes are also drawn as markers on the linked panels.

**Event 1 — Transaction failure rate**
| Panel | Use |
|---|---|
| Completed and failed transfers per minute | the shape of the incident |
| Failure rate per minute vs baseline and threshold | dashed lines: baseline (grey), alert threshold (red) |
| Failure rate by corridor | which payer → payee pair is failing |
| Failures by error code | why (4001 liquidity, 5xxx payee errors, 3303 expired, …) |
| Hub processing errors by phase | errors inside hub services. Errors here but not in the ledger = hub fault |
| Affected transactions | transfer IDs for the ticket; filter by participant |

**Event 2 — Transaction latency**
| Panel | Use |
|---|---|
| Transfer time vs baseline and threshold | p50 and p95 now, baseline, alert line |
| Slowdown by phase (× its own baseline) | the line that climbs is the probable source |
| Time spent per phase | absolute seconds per phase |
| DFSP response time to hub callbacks | identifies a slow participant |
| Transfer duration by corridor | ledger cross-check, whole seconds |

## Challenge 2: Participant Watch panels

The dashboard's **Challenge 2: Participant watch** row contains:

- liquidity position, reserved position, NDC, settlement funds, binding limit, headroom and utilisation;
- utilisation history with warning and critical threshold lines;
- stuck reserved transfers by payee;
- affected stuck, expired and aborted transfers for the selected participant.

The participant selector is reused by the affected-transfer panel and Challenge 2 alert links.

## Reading the baseline

The baseline is the behaviour measured during a normal-load window you choose (default the last 20 minutes; at least 50 finished transfers). It is a measured average and percentile, not a model. Thresholds are set at:

- failure rate: max(minimum %, baseline % + margin)
- latency: max(minimum seconds, baseline p95 × factor)
- phases and DFSPs: × factor of their own baseline

Re-measure after any change to the sandbox, the load rate or the participants, then `deploy`.
