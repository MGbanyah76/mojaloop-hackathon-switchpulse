# MASTER PROMPT: SwitchPulse, Challenge 3: Service Impact and Diagnostics

You are the lead engineer for **SwitchPulse** (Mojaloop Hackathon Liberia 2026, Track 3, Team 2). Challenges 1 and 2 are implemented in this repository and deployed to our Grafana folder `hackathon-team2`. Your job now is **Challenge 3**.

**Extend the existing project.** Do not rebuild it, and do not break Challenges 1 and 2: their tests must stay green.

**Never invent** metric names, label values, deployment names or service relationships. Wherever this prompt says **VERIFY**, confirm the fact against the live Prometheus or Loki (read-only, through the signed-in Grafana browser tab) before you use it. If the Grafana session expires (401), stop and ask me to sign in again. Never handle my credentials.

---

## 1. The challenge (from the track brief)

| Item | Requirement |
|---|---|
| Build | A **component health view** that maps each Mojaloop service to the flows that depend on it (**discovery, agreement, transfer, settlement**), plus a **latency breakdown by phase or service**. |
| Expected output | When a Mojaloop microservice becomes unavailable, the operator sees **which component failed** and **which flows are impacted**. When latency rises, the view **points to the probable source**. |
| Stretch | The alert carries a **link to a runbook step**. |
| Operational event | "A Mojaloop microservice becomes unavailable" → identify the affected component and the associated service impact. |
| Acceptance | Event injected live, detected, reported with affected scope named; alert clears on recovery; repeatable from configuration only; documented. |

---

## 2. What the sandbox actually provides (verified earlier; re-VERIFY before use)

| Source | What we found | Use for Challenge 3 |
|---|---|---|
| **kube-state-metrics** (Prometheus, uid `3bf3714b-080d-41f7-9420-a94167b41236`) | `kube_deployment_status_replicas_available` and `kube_deployment_spec_replicas` for **29 deployments** in namespace `mojaloop`. All 1/1 except `moja-centralledger-handler-transfer-position` at **0/0**. `kube_pod_container_status_restarts_total` present. | **Primary availability signal** for every Mojaloop component, including central-ledger, which has no app metrics. |
| `up` | Only Envoy sidecars (port 15020) for 5 Mojaloop pods + gateways | **Do not use** for service health. It says the proxy is up, not the service. |
| App metrics | Only `moja_ml_*` (ml-api-adapter notification handler) and `moja_als_*` (account-lookup-service). No central-ledger or quoting metrics. | Latency by phase: discovery (`moja_als_ing_getPartiesByTypeAndID`), prepare leg (`moja_ml_tx_transfer_prepare`), fulfil leg (`moja_ml_tx_transfer_fulfil`), callback delivery per DFSP (`moja_ml_notification_event_delivery`, label `dest`) |
| Envoy / Istio sidecar metrics | Scraped for some pods and the ingress/egress gateways (e.g. `callback-egress-gateway`) | **VERIFY** whether `istio_requests_total` / `istio_request_duration_milliseconds_bucket` exist, with `destination_workload` and `response_code`. If yes, they give request rate, error rate and latency per service. |
| Loki (uid `f3441de4-7e0b-4f52-86ed-72aea6d45577`) | Labels `app`, `container`, `service_name`, … Central-ledger prepare handler logs error code **3100** with transfer IDs; the fulfil handler logs connection errors | Supporting signal: error-log rate per service, and evidence in the alert ("component logging connection errors") |

**VERIFY first (step 0 of your work), and report the results before building:**

1. The full list of the 29 deployments (name, spec, available), and any StatefulSets via `kube_statefulset_status_replicas_ready` / `kube_statefulset_replicas` (Kafka, MySQL, Redis may be StatefulSets, possibly in other namespaces).
2. Whether `moja-centralledger-handler-transfer-position` at 0/0 is replaced by a running batch variant (e.g. a name containing `position-batch`). If yes, the 0/0 deployment is intentionally unused and must not be reported as down.
3. Which Istio metrics exist and for which workloads.
4. `kube_pod_status_ready` / `kube_pod_container_status_ready` availability, as a faster "not ready" signal than replica counts.

---

## 3. Service → flow map (configuration, not code)

Create `service_impact:` in `config/switchpulse.yaml`. It maps each component to the flows that depend on it. Build the list from the **verified deployment names**. The table below is the Mojaloop architecture you start from; adjust names to what step 0 finds, and mark anything you cannot confirm as such in a comment.

| Component (match by deployment name) | Discovery | Agreement | Transfer | Settlement | Notes |
|---|:-:|:-:|:-:|:-:|---|
| account-lookup-service (+ its admin, oracle deployments) | ● | | | | party lookup `GET /parties` |
| quoting-service, quoting-service-handler | | ● | | | `POST /quotes` |
| transaction-requests-service | | ● | | | request-to-pay initiation |
| ml-api-adapter service | | | ● | | transfer API entry |
| ml-api-adapter-handler-notification | | | ● | | callbacks to DFSPs |
| centralledger-service (admin / API) | ● | ● | ● | ● | participant and endpoint data used by other services |
| centralledger-handler-transfer-prepare, -position (or -position-batch), -fulfil, -get, -timeout | | | ● | | transfer lifecycle; timeout = expiry clean-up |
| centralsettlement service and handlers (deferred, gross, rules) | | | | ● | settlement windows |
| shared: Kafka, MySQL, callback egress gateway, ingress gateways | ● | ● | ● | ● | everything degrades (VERIFY names and namespaces) |

Per component, the config also holds:
- `severity`: `critical` when the flow stops; `warning` when it degrades (e.g. the timeout handler)
- `runbook`: anchor of its runbook section (section 6)
- `expected`: `false` for deployments intentionally at 0 replicas, so they are ignored

Validate the section in `pulse/config.py`:
- unknown flow names rejected
- every component maps to at least one flow
- every component has a runbook

---

## 4. Detection logic (PromQL in `pulse/queries.py`, single source)

- **Component state** per deployment (only `expected: true` and spec > 0):
  - `available / spec` → **UP** (=1), **DEGRADED** (between 0 and 1), **DOWN** (=0)
  - use `kube_deployment_status_replicas_available` and `kube_deployment_spec_replicas` with `on(namespace, deployment)` matching
  - add the restart signal: `increase(kube_pod_container_status_restarts_total[10m]) > 0` → **RESTARTING**
- **Flow impact**: generate from config, one `label_replace` per component that adds a `flow` label, so one series per (component, flow). Flow status = worst component state within the flow.
  - **VERIFY** your expression doesn't drop series: combining with `or` keeps only the first series per identical label set, so the added `flow` label must make each series unique.
- **No data is never "up"**: if kube-state-metrics stops reporting a deployment, show NO DATA and fire a monitoring-blind alert. Do not show it as healthy.
- **Latency breakdown / probable source**: reuse Challenge 1's phase metrics:
  - per phase: current average ÷ its own baseline (ratio) and absolute seconds
  - per DFSP: callback delivery time (`dest`)
  - per service: Istio request p95 and 5xx rate, if step 0 confirmed them
  - **Probable source** = the phase / service / DFSP with the highest ratio above `phase_factor`, **or** a component that is DOWN / RESTARTING / logging errors at the same time
  - Show this as a ranked table, not prose
- **Loki supporting signal** (optional, only if verified): error-log lines per minute per Mojaloop `app`, from `count_over_time({namespace="mojaloop", app=~"..."} |~ "(?i)error" [5m])`. **VERIFY** the label set first. Use it as evidence in the alert text and the table, never as the only trigger.

---

## 5. Dashboard row: "Challenge 3: Service impact and diagnostics"

1. **Flow status tiles**: Discovery · Agreement · Transfer · Settlement, each UP / DEGRADED / DOWN, coloured.
2. **Component health table**: component · flows it serves · state · available/spec · restarts (10 min) · error logs (5 min) · runbook link.
3. **Service → flow map**: a node graph or text matrix generated from the config. Components in rows, flows in columns, ● cells coloured by the component's live state.
4. **Latency breakdown**:
   - time per phase (seconds) and slowdown × baseline
   - per-DFSP callback time
   - per-service Istio p95, if available
5. **Probable source** table: the top entries by slowdown ratio, with the matching component state.

Every panel shows NO DATA explicitly when its feed is missing.

---

## 6. Alerts (generated, Grafana-managed, folder `hackathon-team2`, default notification policy)

| Rule | Fires when | Message must name |
|---|---|---|
| Component down | available = 0 with spec > 0, for 30 s | component, namespace, **impacted flows** (from the `flow` labels), severity |
| Component degraded / restarting | available < spec, or restarts increased, for 1 min | component, replicas, restart count, impacted flows |
| Flow impaired | a flow's worst component is DOWN | the flow and the list of failed components |
| Latency source | a phase / DFSP / service ratio > `phase_factor` while the Challenge 1 latency alert is firing | the probable source |
| Service-health blind | kube-state-metrics series missing for 2 min | data-source problem |

**Stretch, runbook link:**
- Create `docs/RUNBOOK.md` with one section per component: what it does, which flows break, first checks (pods, logs query, dependencies), escalation contact (placeholder for facilitators).
- Each alert carries the annotation `runbook_url` pointing at that section (repository URL or a Grafana text panel anchor; keep the base URL in config).

Each rule must resolve when the condition clears. Deploy via the existing `deploy` (basic auth / browser session as already implemented) and never touch notification policies, data sources or other folders.

---

## 7. Tests

**Automated** (simulated data, clearly marked in `tests/fixtures.py`):
- config validation of the service map
- PromQL generated for every component and flow parses
- `label_replace` output gives one unique series per (component, flow)
- `expected: false` and spec = 0 deployments are ignored
- flow status takes the worst component state
- no-data handling
- alert annotations contain component, flows and `runbook_url`
- rendered dashboard has no overlapping panels and no MySQL references while `ledger_db.enabled` is false

Extend the mock Grafana where needed.

**Live (Test E: service unavailable)**: the sandbox is shared by all tracks, so **do not scale, stop or delete any deployment yourself**. Prepare a request to the facilitators:
1. Ask them to scale **one** low-impact deployment (suggestion: `transaction-requests-service` or `quoting-service-handler`, whichever they prefer) to 0 for 2 minutes at an agreed time, then back to 1.
2. Expected: component-down alert naming the component and the impacted flow (Agreement), tiles turn red, runbook link present; RESOLVED after it is scaled back up.
3. Record timestamps, screenshots and alert payloads in `evidence/`, and the results in `docs/TESTING.md`.

If the facilitators don't allow it, document that, and demonstrate the latency-source half instead with the existing delay test on our own DFSP (wallet2). Never present simulated data as a live result.

---

## 8. How to work and report

1. **Step 0 checks** (section 2): report the deployment list, Istio and Loki findings, and your proposed service map. **Wait for my confirmation.**
2. Implement in small steps: config → queries → dashboard row → alerts → runbook → tests → docs. Run the full test suite after each step.
3. `render --profile sandbox`. Check that every Prometheus target uses uid `3bf3714b-…`. Then deploy to `hackathon-team2` and verify each new panel shows data (state the time range used).
4. Update README, docs/ARCHITECTURE.md (add the component layer to the diagram), docs/GRAFANA.md, docs/PANEL_DATA_MAP.md and docs/TESTING.md.
5. **Final report**:
   - files changed
   - test count
   - panel-by-panel live status
   - rules deployed (or why not)
   - the facilitator request text for Test E
   - what remains

### Acceptance checklist

- [ ] Every Mojaloop deployment mapped to ≥ 1 flow, from verified names; intentional 0-replica deployments ignored
- [ ] Flow tiles and the component table show live data
- [ ] Component-down alert names the component and impacted flows, carries a runbook link, and resolves on recovery
- [ ] Latency breakdown ranks the probable source
- [ ] No data never shown as healthy; blind alert present
- [ ] Everything driven by config; tests pass; docs and dashboard JSON updated
- [ ] Test E done with facilitators, or documented as not permitted
