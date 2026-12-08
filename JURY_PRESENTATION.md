# SwitchPulse — Jury Presentation Guide

**Project:** SwitchPulse — Hub Operations & Observability

**Track:** Mojaloop Hackathon Track 3

**Presentation note:** Team 2 is the participant label in the current sandbox
configuration. Individual team member names were not verified and should be
added by the team before presenting.

## 1. Opening and Introduction

### Spoken opening

> Good morning/afternoon. We are presenting SwitchPulse, our Track 3 project
> for Mojaloop hub operations and observability. SwitchPulse brings together
> the monitoring signals that are available to us—Prometheus metrics, Loki
> diagnostics, and Grafana alert state—in a focused operations view. A central
> design decision is that the dashboard distinguishes observed facts from
> missing telemetry. It does not infer a successful payment from a healthy
> service or invent transaction records where the sandbox does not expose them.

### Introduce the project

Say that SwitchPulse is both a Python monitoring toolkit and a separate
read-only web dashboard that complements the existing Grafana interface. Use
the verified team/project details only; do not invent a roster or claim a
dedicated hosted deployment.

## 2. The Problem

Explain that hub operators need to correlate several different operational
questions:

- **Transaction visibility:** Did a transfer reach a final outcome, and which
  participants were involved? Generic request counters do not answer this.
- **Participant monitoring:** Is a participant responsive to callbacks, or is
  there simply no recent traffic? Lack of traffic must not be interpreted as
  participant failure.
- **Service health:** Are expected workloads available? Replica state is useful
  but does not prove the application is processing payments successfully.
- **Latency and performance:** Which transfer leg or service is slowing down?
  Per-leg histograms do not automatically provide an end-to-end duration.
- **Error identification:** Which service logs show errors, and do they include
  a code or transfer ID? A sample of error logs is not a complete business
  failure count.
- **Operational diagnostics:** Operators need a practical place to inspect
  telemetry, but also need to know whether a view is empty because there is no
  matching data, access is blocked, or a signal has not been instrumented.

These distinctions matter because an incorrect “healthy” or “failed payment”
claim can mislead incident response and erode trust in the monitoring system.

## 3. Our Solution

SwitchPulse provides:

1. A local React operations dashboard with clear source status, time range,
   refresh control, performance charts, configured participant callback
   summaries, service replica state, current Grafana alerts, and Loki
   diagnostics.
2. A Python API that issues fixed, read-only Prometheus and Loki queries through
   Grafana's existing data-source API.
3. A Python CLI/configuration toolkit for source checks, baseline capture,
   dashboard/rule rendering, and Grafana deployment when an authorized operator
   has the necessary permission.
4. An external link to the existing Grafana dashboard. The web app is separate
   and does not rewrite Grafana.

Emphasize that transaction outcomes, general participant availability,
liquidity, and reserved-transfer state remain **NO DATA** until authoritative
telemetry is available.

## 4. System Architecture

### Diagram

```mermaid
flowchart LR
  Hub[Mojaloop hub and services] -->|metrics| Prom[(Prometheus)]
  Hub -->|logs| Loki[(Loki)]
  Prom --> PDS[Grafana Prometheus data source]
  Loki --> LDS[Grafana Loki data source]
  PDS --> Grafana[Grafana]
  LDS --> Grafana
  Grafana -->|authorized read-only queries| API[SwitchPulse Python API]
  API -->|/api| Web[React/Vite dashboard]
  Web -->|separate browser tab| Existing[Existing Grafana dashboard]
  Postman[Postman transaction workflow] -. operator initiated only .-> Hub
```

### Explain the data flow

- Mojaloop services emit or are observed through the monitoring systems already
  made available in the environment. Prometheus stores time-series metrics;
  Loki stores logs.
- Grafana has configured data sources for Prometheus and Loki. SwitchPulse does
  not create or change those sources.
- The Python backend authenticates to Grafana server-side and requests
  read-only data using the configured data-source UIDs. Credentials are not
  sent to the browser.
- The React frontend displays the API response. If authentication or source
  permissions are absent, it reports **BLOCKED**; when a query succeeds but
  returns no series, it reports **NO DATA**.
- The Grafana dashboard remains an independent interface. Postman is a
  separate operator-run test workflow and is not connected to a transaction
  button in SwitchPulse.

## 5. Demonstrating the Features

### Before the presentation

1. If demonstrating the custom dashboard, start the Python API from
   `switchpulse/` with `python -m pulse.web --profile sandbox`.
2. Start the frontend from `switchpulse/web-dashboard/` with `npm run dev`
   (on Windows PowerShell, `npm.cmd run dev`).
3. Confirm whether the backend has an authorized Grafana token. If not, leave
   the source badges in **BLOCKED** and plan to explain the limitation
   accurately. Do not copy a browser session or add a token to the frontend.
4. Open the Grafana dashboard separately only if your own authorized account
   can access it. Do not assume that the configured URL proves it is reachable.
5. Keep access documents, personal identifiers, credentials, and unredacted
   transaction responses off-screen.

### Operations overview

**Show:** Overview cards for prepare/fulfil p95, prepare samples, prepare
request rate, active-participant status, terminal outcomes, and the service
replica summary.

**Say:** “These are measurements from their named signal sources. Prepare
request rate is not the number of completed payments. Active participants and
terminal outcomes remain NO DATA because the available telemetry cannot prove
those facts.”

### Transaction monitoring

**Show:** The transaction section and its explicit NO DATA explanation.

**Say:** “The current metrics and partial diagnostic logs do not provide a
complete transfer ledger with final state, payer, payee, and timestamp. We keep
this panel explicit rather than infer a transaction result from an unrelated
service metric.”

### Participant monitoring

**Show:** The `team2` and `wallet2` cards. If data access is working, point to
callback attempts, the sample-gated failure percentage, and callback latency.

**Say:** “This is callback evidence for the configured destinations, not a
general participant health check. NO RECENT ACTIVITY means we have no recent
callback samples; it does not mean the DFSP is inactive. Liquidity and
utilisation are not exposed in the current web data path.”

### Service health

**Show:** Kubernetes replica counts and statuses, then the Istio request
telemetry table.

**Say:** “Replica status tells us whether the configured workload replicas are
available. Istio 5xx is a service-request signal, not a payment failure rate.
The service-to-flow labels marked assumed need confirmation from the owning
service teams.”

### Latency and performance

**Show:** Prepare/fulfil p50, p95 and p99, the percentile trend, and prepare
request-rate trend. Use the chosen time-range control.

**Say:** “These are separate operation legs calculated from the configured
histograms; they are not an end-to-end transaction duration. A missing value
means no qualifying series was returned, not zero latency.”

### Alerts and incidents

**Show:** Current Grafana alerts. If this section is BLOCKED, show the status
message; if connected with no alerts, show the empty state.

**Say:** “This is a read-only view of current alert state. An empty alert list
does not assert that every service is healthy. This web app does not provision
rules or configure notification delivery.”

### Logs and diagnostics

**Show:** Loki source status, log table, service/error fields, and local search
and severity filters. Avoid displaying sensitive log content.

**Say:** “These are matching diagnostic lines from Loki, with common sensitive
patterns redacted before display. A log sample can help investigation, but it is
not a complete list of failed transfers.”

### Grafana integration

**Show:** The Grafana navigation link. Open it only if authorized access is
available.

**Say:** “Grafana remains the existing monitoring interface. SwitchPulse
complements it; it does not replace or modify the shared dashboard.”

## 6. Live Transaction Demonstration

The repository has Postman collection and environment artifacts, including
`Hackathon (DFSP transaction).postman_collection.json` and
`hackathon.postman_environment.json`. The flow includes send-money and
acceptance steps. This section is a procedure, not a claim that a transaction
has been performed or that the configured participant is currently active.

### Safety and authorization gate

Do not proceed unless the facilitator has authorized the exact sandbox test,
the environment/participants have been confirmed active, and the team has
verified the correct test environment and signing setup. Use only a
facilitator-approved test amount and identifiers. Never display a private key,
token, password, full phone number, or unredacted access document. Do not use
the SwitchPulse web dashboard to initiate a transaction.

### Demonstration sequence

1. In Postman, select the approved collection and environment. Verify the
   source and destination participants against the approved test assignment
   without exposing personal identifiers on the projector.
2. Confirm that the request sequence uses the selected environment variables
   consistently. Verify the team signing-key configuration privately; do not
   open or display the key contents.
3. With explicit authorization, send one small test transfer using the
   collection's prescribed request sequence. Follow the actual returned
   collection state for any acceptance requests; do not assume that a request
   succeeded because it was submitted.
4. Record the UTC timestamp and the transaction/transfer ID in private test
   notes. Redact identifiers and credentials before showing evidence.
5. In Grafana, inspect the prepare/fulfil counters and histograms for a
   corresponding time-window change. These metrics can show operation activity
   or latency, but do not by themselves establish the transfer's final outcome.
6. In Loki, search the relevant service and time window for diagnostic lines.
   Look for an error code or transfer ID only if the real emitted log contains
   it. Do not interpret absence of a log match as proof that the transfer was
   successful.
7. Compare the Postman response with the available Prometheus/Loki evidence.
   Report each source separately and state clearly if telemetry did not capture
   enough information to correlate the event.

### If telemetry does not capture the transaction

Say: “The test request response is our client-side evidence. The available
Prometheus/Loki sources did not expose a complete transaction outcome or enough
fields to correlate it reliably, so we are not presenting a metric or log as
proof of completion. This identifies the instrumentation gap we need to close.”

Do not generate fake series, replay a financial operation for appearance, or
claim an end-to-end monitoring success based only on a prepare counter.

## 7. Technical Decisions

- **Prometheus** is used for numeric time-series signals such as latency,
  callback counters, Kubernetes replicas, and Istio requests.
- **Loki** is used for searchable service diagnostics. Log matches stay
  explicitly separate from transfer outcome counts.
- **Grafana** remains the existing visualization, data-source, and alerting
  platform. It is used as the authorized query boundary for the web backend.
- **React, TypeScript, and Vite** provide an interactive and responsive
  browser interface. Recharts visualizes the available time-series.
- **Python** reuses the repository's Grafana client, config, and query logic
  without exposing credentials to the browser.
- **Both Grafana and SwitchPulse are retained** because Grafana is the shared
  monitoring interface, while the custom app offers a focused operations
  overview. The custom app is not a Grafana replacement.
- **No-data-first behavior** protects operator trust: absence of a signal is
  reported as absence, not translated into success or health.

## 8. Challenges and Limitations

### Missing telemetry

The available sources do not expose a complete terminal transfer outcome
counter or state stream with transfer ID, payer/payee roles, and timestamps.
They also do not supply the participant position/limit snapshots and
reserved-state history needed for liquidity or stuck-reserved monitoring.
Prepare/fulfil histograms represent individual legs, not end-to-end duration.

### Grafana authentication and server-side access

The API requires authorized server-side Grafana credentials. A signed-in
browser session is not reused by the local Python backend. A Viewer login may
not permit all data-source or alert API queries; the relevant source can remain
BLOCKED until a facilitator supplies appropriate least-privilege access.

### What is implemented and what remains

- Implemented: local web UI, Python read-only API, source-specific error states,
  metrics/log query construction, charts, callback summaries, service replica
  view, current alert read, log filtering/redaction, and the Grafana link.
- Requires authorized access: live local Prometheus/Loki queries and possibly
  alert reads. The current build does not prove that the shared endpoint works
  from the local backend.
- Requires instrumentation: authoritative transfer outcomes, corridor
  attribution, end-to-end latency, general participant health, liquidity, and
  reserved-transfer state.
- Not verified: a public/dedicated web deployment, production authentication,
  live alert delivery, or a current live Postman transaction.
- Not complete: one Python test expects `hub_participant_headroom` in generated
  admin-exporter expressions and fails in the current test suite.

### Honest live status script

If the backend source badges are BLOCKED, say:

> “The interface and read-only query path are implemented, but this run has no
> server-side Grafana credential with which to query the shared sources. We are
> showing the access limitation directly rather than substituting demo data.
> With facilitator-approved query access, the same panels query the configured
> Prometheus and Loki sources.”

If data is connected but empty, say:

> “The query completed, but it returned no matching samples in this time range.
> That is NO DATA, not a healthy-state assertion.”

## 9. Impact and Future Improvements

SwitchPulse gives hub operators one place to distinguish service-level signals,
latency samples, callback activity, alert state, and diagnostic logs. The
explicit source and no-data states can reduce false conclusions during
investigation.

Potential next steps, subject to service-owner and facilitator approval:

- Instrument complete timestamped transfer outcomes and structured
  participant-role/error events.
- Add end-to-end transfer latency and participant position/limit snapshots.
- Add reserved-transfer state transition timestamps.
- Validate service-to-flow mappings and improve correlation with distributed
  traces.
- Obtain least-privilege backend credentials and verify queries against the
  live sources.
- Add secure deployment, authentication, TLS, monitoring of the dashboard
  itself, and an approved alert lifecycle.
- Resolve the outstanding admin-exporter test assertion.

## 10. Closing Statement

> SwitchPulse is designed to make the available evidence useful without
> overstating it. We have built the read-only dashboard and monitoring query
> path, preserved Grafana as the shared monitoring system, and identified the
> instrumentation needed for complete transaction and participant visibility.
> Our next step is to close those telemetry gaps with the hub and service
> owners, then validate each signal against authorized live traffic. Thank you.

## 11. Possible Jury Questions and Answers

### 1. What operational problem does SwitchPulse solve?

It organizes available hub service, latency, callback, alert, and log signals
in one read-only view while making missing or blocked data explicit. It does
not claim a complete transaction ledger where none is exposed.

### 2. How does SwitchPulse integrate with Mojaloop?

It observes metrics and logs already made available by the environment through
Prometheus, Loki, and Grafana. The web app does not inject itself into the
payment path and does not call Mojaloop transaction APIs.

### 3. Does the dashboard initiate payments?

No. The web API exposes read-only health and dashboard queries. Any test
transaction is a separate, manually authorized Postman operation.

### 4. Why use both Grafana and a custom dashboard?

Grafana remains the existing shared monitoring platform and query boundary.
The custom interface provides a focused operations view and makes telemetry
limitations visible. It does not replace or modify Grafana.

### 5. Does SwitchPulse connect directly to Prometheus and Loki?

The web backend queries those data sources through Grafana's API using their
configured UIDs. This lets the backend use the existing access boundary rather
than putting source credentials in browser code.

### 6. What does BLOCKED mean?

Grafana authentication or authorization prevented the query, or required
backend credentials are missing. It is not the same as a successful query
returning no series.

### 7. What does NO DATA mean?

The source query returned no matching value/log for the selected signal and
window, or that telemetry is not exposed. NO DATA is not zero, success, or
healthy.

### 8. Can you show completed and failed transfer counts?

Not from the current web dashboard sources. The required complete terminal
outcome telemetry is missing. Prepare counters and service errors are not valid
substitutes for business outcomes.

### 9. How are latency percentiles calculated?

The app queries configured Prometheus histogram buckets for the prepare and
fulfil legs over a rolling five-minute window. The returned p50, p95, and p99
describe those legs separately, not end-to-end transaction duration.

### 10. How do you identify a participant as down?

The web app does not infer general participant availability. It reports
callback activity for configured destinations when samples exist. A lack of
callbacks is shown as no recent activity, not inactive.

### 11. Are Istio 5xx values counted as failed transfers?

No. They represent service-level HTTP request responses and are displayed
separately. A transaction can have a different business outcome from an HTTP
request's status.

### 12. What can Loki tell you about a transaction?

Only what a particular emitted log line actually contains. Some diagnostic
lines may include an error code or transfer ID, but the logs are not complete
or structured enough to form a reliable outcome ledger.

### 13. Are alert notifications configured and tested?

The web app only reads current Grafana alert state. It does not configure alert
rules, contact points, notification policies, or prove that notifications
reach an operator.

### 14. How are credentials protected?

The Grafana token is configured server-side and is not returned to frontend
JavaScript. The local API binds to loopback by default. The current server is
not suitable for public exposure without authentication, TLS, and an approved
deployment security model.

### 15. Is the custom web app deployed on the hackathon host?

That has not been verified. The repository contains local run/build
instructions, but no verified production deployment manifest or deployment
pipeline for the custom web app.

### 16. How does the system scale?

The current app is a small local dashboard that polls Grafana on a configurable
interval. Before scaling to multiple operators or high query volume, we would
add server-side caching/rate controls, authentication, deployment monitoring,
and load testing against an approved environment.

### 17. Why is the current web backend read-only?

The project's purpose is observability, and read-only access reduces risk to
the shared sandbox. Transaction testing remains a separate operator-controlled
workflow.

### 18. What data would unblock transaction monitoring?

A complete timestamped terminal outcome event/counter, with transfer identity
and outcome. Corridor reporting additionally needs payer/payee roles.
End-to-end latency needs a dedicated duration measurement correlated to the
transfer.

### 19. What data would unblock participant liquidity monitoring?

Approved position and limit data, ideally periodic participant/currency
snapshots, plus reserved-position and state-transition information. The
optional exporter exists in the repository but has not been validated against
live sandbox credentials.

### 20. What has been tested?

The frontend TypeScript/Vite production build succeeded. The current Python
test run produced 56 passes and one failure: an admin-exporter test expects
`hub_participant_headroom` in the generated expressions. Mock-based tests do
not prove live Grafana connectivity or production deployment.

### 21. What would you do next?

First, obtain authorized server-side query access and validate every live
query. In parallel, agree with hub/service owners on terminal outcome,
participant, liquidity, reserved-state, and end-to-end latency
instrumentation. Then validate with an explicitly authorized test transaction
and compare evidence from Postman, Prometheus, and Loki without treating any
single source as more complete than it is.
