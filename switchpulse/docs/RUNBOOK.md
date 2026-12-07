# SwitchPulse service-impact runbook

This runbook contains read-only first-response steps for configured Challenge 3 components.
Do not scale, stop, delete, restart or otherwise mutate shared sandbox services. Ask the facilitators/service owner to perform any approved fault or recovery action.

## Shared first checks

1. In Grafana, confirm the `Component health by flow` row is set to the expected time range and check whether the status is DOWN, DEGRADED, RESTARTING or NO DATA.
2. Check the named workload and its pods with the read-only `kubectl get` / `kubectl describe` commands in the component section below.
3. Inspect recent component logs without copying credentials, keys, transfer payloads or personal data into tickets. Loki error counts are disabled until its service-specific query is re-verified.
4. Check the listed flow and its configured dependencies. Relationships marked `assumed` are proposals, not a confirmed call graph; verify them with the service owner before declaring impact.
5. Escalate with UTC timestamps, component/namespace, flow, replica counts, restart increase, dashboard/rule URL and sanitized evidence.

Escalation contact: **[Mojaloop hackathon facilitator / service owner - add approved contact]**.

## `moja-account-lookup-service` {#moja-account-lookup-service}

- **Resource:** `deployment` `mojaloop/moja-account-lookup-service`.
- **Proposed impact:** Discovery. Mapping status: **assumed**; severity: **critical**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-account-lookup-service`; `kubectl -n mojaloop describe deployment/moja-account-lookup-service`; `kubectl -n mojaloop logs deployment/moja-account-lookup-service --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-account-lookup-service-admin` {#moja-account-lookup-service-admin}

- **Resource:** `deployment` `mojaloop/moja-account-lookup-service-admin`.
- **Proposed impact:** Discovery. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-account-lookup-service-admin`; `kubectl -n mojaloop describe deployment/moja-account-lookup-service-admin`; `kubectl -n mojaloop logs deployment/moja-account-lookup-service-admin --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-als-msisdn-oracle` {#moja-als-msisdn-oracle}

- **Resource:** `deployment` `mojaloop/moja-als-msisdn-oracle`.
- **Proposed impact:** Discovery. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-als-msisdn-oracle`; `kubectl -n mojaloop describe deployment/moja-als-msisdn-oracle`; `kubectl -n mojaloop logs deployment/moja-als-msisdn-oracle --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-quoting-service` {#moja-quoting-service}

- **Resource:** `deployment` `mojaloop/moja-quoting-service`.
- **Proposed impact:** Agreement. Mapping status: **assumed**; severity: **critical**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-quoting-service`; `kubectl -n mojaloop describe deployment/moja-quoting-service`; `kubectl -n mojaloop logs deployment/moja-quoting-service --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-quoting-service-handler` {#moja-quoting-service-handler}

- **Resource:** `deployment` `mojaloop/moja-quoting-service-handler`.
- **Proposed impact:** Agreement. Mapping status: **assumed**; severity: **critical**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-quoting-service-handler`; `kubectl -n mojaloop describe deployment/moja-quoting-service-handler`; `kubectl -n mojaloop logs deployment/moja-quoting-service-handler --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-transaction-requests-service` {#moja-transaction-requests-service}

- **Resource:** `deployment` `mojaloop/moja-transaction-requests-service`.
- **Proposed impact:** Agreement. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-transaction-requests-service`; `kubectl -n mojaloop describe deployment/moja-transaction-requests-service`; `kubectl -n mojaloop logs deployment/moja-transaction-requests-service --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-ml-api-adapter-service` {#moja-ml-api-adapter-service}

- **Resource:** `deployment` `mojaloop/moja-ml-api-adapter-service`.
- **Proposed impact:** Transfer. Mapping status: **assumed**; severity: **critical**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-ml-api-adapter-service`; `kubectl -n mojaloop describe deployment/moja-ml-api-adapter-service`; `kubectl -n mojaloop logs deployment/moja-ml-api-adapter-service --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-ml-api-adapter-handler-notification` {#moja-ml-api-adapter-handler-notification}

- **Resource:** `deployment` `mojaloop/moja-ml-api-adapter-handler-notification`.
- **Proposed impact:** Transfer. Mapping status: **assumed**; severity: **critical**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-ml-api-adapter-handler-notification`; `kubectl -n mojaloop describe deployment/moja-ml-api-adapter-handler-notification`; `kubectl -n mojaloop logs deployment/moja-ml-api-adapter-handler-notification --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-centralledger-service` {#moja-centralledger-service}

- **Resource:** `deployment` `mojaloop/moja-centralledger-service`.
- **Proposed impact:** Discovery, Agreement, Transfer, Settlement. Mapping status: **assumed**; severity: **critical**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-centralledger-service`; `kubectl -n mojaloop describe deployment/moja-centralledger-service`; `kubectl -n mojaloop logs deployment/moja-centralledger-service --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-centralledger-handler-admin-transfer` {#moja-centralledger-handler-admin-transfer}

- **Resource:** `deployment` `mojaloop/moja-centralledger-handler-admin-transfer`.
- **Proposed impact:** Transfer. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-centralledger-handler-admin-transfer`; `kubectl -n mojaloop describe deployment/moja-centralledger-handler-admin-transfer`; `kubectl -n mojaloop logs deployment/moja-centralledger-handler-admin-transfer --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-centralledger-handler-transfer-prepare` {#moja-centralledger-handler-transfer-prepare}

- **Resource:** `deployment` `mojaloop/moja-centralledger-handler-transfer-prepare`.
- **Proposed impact:** Transfer. Mapping status: **assumed**; severity: **critical**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-centralledger-handler-transfer-prepare`; `kubectl -n mojaloop describe deployment/moja-centralledger-handler-transfer-prepare`; `kubectl -n mojaloop logs deployment/moja-centralledger-handler-transfer-prepare --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-centralledger-handler-transfer-fulfil` {#moja-centralledger-handler-transfer-fulfil}

- **Resource:** `deployment` `mojaloop/moja-centralledger-handler-transfer-fulfil`.
- **Proposed impact:** Transfer. Mapping status: **assumed**; severity: **critical**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-centralledger-handler-transfer-fulfil`; `kubectl -n mojaloop describe deployment/moja-centralledger-handler-transfer-fulfil`; `kubectl -n mojaloop logs deployment/moja-centralledger-handler-transfer-fulfil --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-centralledger-handler-transfer-get` {#moja-centralledger-handler-transfer-get}

- **Resource:** `deployment` `mojaloop/moja-centralledger-handler-transfer-get`.
- **Proposed impact:** Transfer. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-centralledger-handler-transfer-get`; `kubectl -n mojaloop describe deployment/moja-centralledger-handler-transfer-get`; `kubectl -n mojaloop logs deployment/moja-centralledger-handler-transfer-get --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-centralledger-handler-timeout` {#moja-centralledger-handler-timeout}

- **Resource:** `deployment` `mojaloop/moja-centralledger-handler-timeout`.
- **Proposed impact:** Transfer. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-centralledger-handler-timeout`; `kubectl -n mojaloop describe deployment/moja-centralledger-handler-timeout`; `kubectl -n mojaloop logs deployment/moja-centralledger-handler-timeout --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-centralledger-handler-transfer-position` {#moja-centralledger-handler-transfer-position}

- **Resource:** `deployment` `mojaloop/moja-centralledger-handler-transfer-position`.
- **Proposed impact:** Transfer. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Intentionally ignored (`expected: false`); do not report as down.
- **First checks:** `kubectl -n mojaloop get deployment/moja-centralledger-handler-transfer-position`; `kubectl -n mojaloop describe deployment/moja-centralledger-handler-transfer-position`; `kubectl -n mojaloop logs deployment/moja-centralledger-handler-transfer-position --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-handler-pos-batch` {#moja-handler-pos-batch}

- **Resource:** `deployment` `mojaloop/moja-handler-pos-batch`.
- **Proposed impact:** Transfer. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-handler-pos-batch`; `kubectl -n mojaloop describe deployment/moja-handler-pos-batch`; `kubectl -n mojaloop logs deployment/moja-handler-pos-batch --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-centralsettlement-service` {#moja-centralsettlement-service}

- **Resource:** `deployment` `mojaloop/moja-centralsettlement-service`.
- **Proposed impact:** Settlement. Mapping status: **assumed**; severity: **critical**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-centralsettlement-service`; `kubectl -n mojaloop describe deployment/moja-centralsettlement-service`; `kubectl -n mojaloop logs deployment/moja-centralsettlement-service --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-centralsettlement-handler-deferredsettlement` {#moja-centralsettlement-handler-deferredsettlement}

- **Resource:** `deployment` `mojaloop/moja-centralsettlement-handler-deferredsettlement`.
- **Proposed impact:** Settlement. Mapping status: **assumed**; severity: **critical**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-centralsettlement-handler-deferredsettlement`; `kubectl -n mojaloop describe deployment/moja-centralsettlement-handler-deferredsettlement`; `kubectl -n mojaloop logs deployment/moja-centralsettlement-handler-deferredsettlement --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-centralsettlement-handler-rules` {#moja-centralsettlement-handler-rules}

- **Resource:** `deployment` `mojaloop/moja-centralsettlement-handler-rules`.
- **Proposed impact:** Settlement. Mapping status: **assumed**; severity: **critical**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-centralsettlement-handler-rules`; `kubectl -n mojaloop describe deployment/moja-centralsettlement-handler-rules`; `kubectl -n mojaloop logs deployment/moja-centralsettlement-handler-rules --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `reporting-aggregator-svc` {#reporting-aggregator-svc}

- **Resource:** `deployment` `mojaloop/reporting-aggregator-svc`.
- **Proposed impact:** Transfer, Settlement. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/reporting-aggregator-svc`; `kubectl -n mojaloop describe deployment/reporting-aggregator-svc`; `kubectl -n mojaloop logs deployment/reporting-aggregator-svc --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-simulator` {#moja-simulator}

- **Resource:** `deployment` `mojaloop/moja-simulator`.
- **Proposed impact:** Transfer. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-simulator`; `kubectl -n mojaloop describe deployment/moja-simulator`; `kubectl -n mojaloop logs deployment/moja-simulator --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `moja-ml-testing-toolkit-frontend` {#moja-ml-testing-toolkit-frontend}

- **Resource:** `deployment` `mojaloop/moja-ml-testing-toolkit-frontend`.
- **Proposed impact:** Transfer. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/moja-ml-testing-toolkit-frontend`; `kubectl -n mojaloop describe deployment/moja-ml-testing-toolkit-frontend`; `kubectl -n mojaloop logs deployment/moja-ml-testing-toolkit-frontend --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `merchant-registry-acquirer-frontend-deployment` {#merchant-registry-acquirer-frontend-deployment}

- **Resource:** `deployment` `mojaloop/merchant-registry-acquirer-frontend-deployment`.
- **Proposed impact:** Discovery. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/merchant-registry-acquirer-frontend-deployment`; `kubectl -n mojaloop describe deployment/merchant-registry-acquirer-frontend-deployment`; `kubectl -n mojaloop logs deployment/merchant-registry-acquirer-frontend-deployment --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `merchant-registry-acquirer-backend-deployment` {#merchant-registry-acquirer-backend-deployment}

- **Resource:** `deployment` `mojaloop/merchant-registry-acquirer-backend-deployment`.
- **Proposed impact:** Discovery. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/merchant-registry-acquirer-backend-deployment`; `kubectl -n mojaloop describe deployment/merchant-registry-acquirer-backend-deployment`; `kubectl -n mojaloop logs deployment/merchant-registry-acquirer-backend-deployment --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `merchant-registry-registry-oracle-deployment` {#merchant-registry-registry-oracle-deployment}

- **Resource:** `deployment` `mojaloop/merchant-registry-registry-oracle-deployment`.
- **Proposed impact:** Discovery. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/merchant-registry-registry-oracle-deployment`; `kubectl -n mojaloop describe deployment/merchant-registry-registry-oracle-deployment`; `kubectl -n mojaloop logs deployment/merchant-registry-registry-oracle-deployment --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `mfi-account-oracle` {#mfi-account-oracle}

- **Resource:** `deployment` `mojaloop/mfi-account-oracle`.
- **Proposed impact:** Discovery. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/mfi-account-oracle`; `kubectl -n mojaloop describe deployment/mfi-account-oracle`; `kubectl -n mojaloop logs deployment/mfi-account-oracle --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `mojaloop-kafka-entity-operator` {#mojaloop-kafka-entity-operator}

- **Resource:** `deployment` `mojaloop/mojaloop-kafka-entity-operator`.
- **Proposed impact:** Discovery, Agreement, Transfer, Settlement. Mapping status: **assumed**; severity: **critical**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/mojaloop-kafka-entity-operator`; `kubectl -n mojaloop describe deployment/mojaloop-kafka-entity-operator`; `kubectl -n mojaloop logs deployment/mojaloop-kafka-entity-operator --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `mojaloop-kafka-cruise-control` {#mojaloop-kafka-cruise-control}

- **Resource:** `deployment` `mojaloop/mojaloop-kafka-cruise-control`.
- **Proposed impact:** Discovery, Agreement, Transfer, Settlement. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/mojaloop-kafka-cruise-control`; `kubectl -n mojaloop describe deployment/mojaloop-kafka-cruise-control`; `kubectl -n mojaloop logs deployment/mojaloop-kafka-cruise-control --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `mojaloop-kafka-kafka-exporter` {#mojaloop-kafka-kafka-exporter}

- **Resource:** `deployment` `mojaloop/mojaloop-kafka-kafka-exporter`.
- **Proposed impact:** Discovery, Agreement, Transfer, Settlement. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop get deployment/mojaloop-kafka-kafka-exporter`; `kubectl -n mojaloop describe deployment/mojaloop-kafka-kafka-exporter`; `kubectl -n mojaloop logs deployment/mojaloop-kafka-kafka-exporter --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `central-ledger-db-haproxy` {#central-ledger-db-haproxy}

- **Resource:** `statefulset` `mojaloop-db/central-ledger-db-haproxy`.
- **Proposed impact:** Discovery, Agreement, Transfer, Settlement. Mapping status: **assumed**; severity: **critical**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop-db get statefulset/central-ledger-db-haproxy`; `kubectl -n mojaloop-db describe statefulset/central-ledger-db-haproxy`; `kubectl -n mojaloop-db logs statefulset/central-ledger-db-haproxy --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `central-ledger-db-pxc` {#central-ledger-db-pxc}

- **Resource:** `statefulset` `mojaloop-db/central-ledger-db-pxc`.
- **Proposed impact:** Discovery, Agreement, Transfer, Settlement. Mapping status: **assumed**; severity: **critical**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop-db get statefulset/central-ledger-db-pxc`; `kubectl -n mojaloop-db describe statefulset/central-ledger-db-pxc`; `kubectl -n mojaloop-db logs statefulset/central-ledger-db-pxc --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `account-lookup-db-haproxy` {#account-lookup-db-haproxy}

- **Resource:** `statefulset` `mojaloop-db/account-lookup-db-haproxy`.
- **Proposed impact:** Discovery. Mapping status: **assumed**; severity: **critical**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop-db get statefulset/account-lookup-db-haproxy`; `kubectl -n mojaloop-db describe statefulset/account-lookup-db-haproxy`; `kubectl -n mojaloop-db logs statefulset/account-lookup-db-haproxy --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `account-lookup-db-pxc` {#account-lookup-db-pxc}

- **Resource:** `statefulset` `mojaloop-db/account-lookup-db-pxc`.
- **Proposed impact:** Discovery. Mapping status: **assumed**; severity: **critical**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop-db get statefulset/account-lookup-db-pxc`; `kubectl -n mojaloop-db describe statefulset/account-lookup-db-pxc`; `kubectl -n mojaloop-db logs statefulset/account-lookup-db-pxc --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `mfi-account-oracle-db-haproxy` {#mfi-account-oracle-db-haproxy}

- **Resource:** `statefulset` `mojaloop-db/mfi-account-oracle-db-haproxy`.
- **Proposed impact:** Discovery. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop-db get statefulset/mfi-account-oracle-db-haproxy`; `kubectl -n mojaloop-db describe statefulset/mfi-account-oracle-db-haproxy`; `kubectl -n mojaloop-db logs statefulset/mfi-account-oracle-db-haproxy --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `mfi-account-oracle-db-pxc` {#mfi-account-oracle-db-pxc}

- **Resource:** `statefulset` `mojaloop-db/mfi-account-oracle-db-pxc`.
- **Proposed impact:** Discovery. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n mojaloop-db get statefulset/mfi-account-oracle-db-pxc`; `kubectl -n mojaloop-db describe statefulset/mfi-account-oracle-db-pxc`; `kubectl -n mojaloop-db logs statefulset/mfi-account-oracle-db-pxc --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].

## `redis-ha-server` {#redis-ha-server}

- **Resource:** `statefulset` `redis/redis-ha-server`.
- **Proposed impact:** Discovery, Agreement, Transfer, Settlement. Mapping status: **assumed**; severity: **warning**.
- **Expectation:** Expected and monitored.
- **First checks:** `kubectl -n redis get statefulset/redis-ha-server`; `kubectl -n redis describe statefulset/redis-ha-server`; `kubectl -n redis logs statefulset/redis-ha-server --all-containers --since=10m`.
- **Dependencies:** review the configured flow cells in `service_impact.components`; confirm assumed relationships with the owning service team.
- **Escalation:** [Mojaloop hackathon facilitator / service owner - add approved contact].
