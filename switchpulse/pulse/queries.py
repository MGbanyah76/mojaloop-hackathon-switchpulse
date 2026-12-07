"""
Single source of every SQL and PromQL expression SwitchPulse uses.

The dashboard, the alert rules, the baseline capture and the checks all build
their queries here, so a fix in one place applies everywhere.

SQL targets the Mojaloop central_ledger schema (MySQL):
  transferStateChange(transferStateChangeId, transferId, transferStateId, reason, createdDate)
  transferError(transferId PK, transferStateChangeId, errorCode, errorDescription, createdDate)
  transferParticipant(transferId, participantCurrencyId, transferParticipantRoleTypeId, ...)
  transferParticipantRoleType(transferParticipantRoleTypeId, name)   PAYER_DFSP / PAYEE_DFSP
  participantCurrency(participantCurrencyId, participantId, currencyId, ...)
  participant(participantId, name, ...)
  transfer(transferId, amount, currencyId, ...)
"""


def _in(values):
    return ", ".join("'" + str(v).replace("'", "''") + "'" for v in values)


class Sql:
    """SQL builders. `time_filter` is either a Grafana macro such as
    "$__timeFilter(tsc.createdDate)" (dashboards, baseline) or a plain predicate
    such as "tsc.createdDate >= NOW() - INTERVAL 5 MINUTE" (alert rules, which
    must use the database clock, the same clock central-ledger writes with)."""

    def __init__(self, states):
        self.ok = list(states["success"])
        self.fail = list(states["failure"])
        self.final = self.ok + self.fail

    @staticmethod
    def window(minutes, col="tsc.createdDate"):
        return f"{col} >= NOW() - INTERVAL {int(minutes)} MINUTE"

    # Payer and payee for each transfer. One row per role per transfer in P2P;
    # COUNT(DISTINCT transferId) protects the counts if a transfer has more.
    def parties_join(self, alias="tsc"):
        return f"""JOIN transferParticipant tpa ON tpa.transferId = {alias}.transferId
JOIN transferParticipantRoleType ra ON ra.transferParticipantRoleTypeId = tpa.transferParticipantRoleTypeId AND ra.name = 'PAYER_DFSP'
JOIN participantCurrency pca ON pca.participantCurrencyId = tpa.participantCurrencyId
JOIN participant pa ON pa.participantId = pca.participantId
JOIN transferParticipant tpb ON tpb.transferId = {alias}.transferId
JOIN transferParticipantRoleType rb ON rb.transferParticipantRoleTypeId = tpb.transferParticipantRoleTypeId AND rb.name = 'PAYEE_DFSP'
JOIN participantCurrency pcb ON pcb.participantCurrencyId = tpb.participantCurrencyId
JOIN participant pb ON pb.participantId = pcb.participantId"""

    def _completed(self):
        return f"COUNT(DISTINCT CASE WHEN tsc.transferStateId IN ({_in(self.ok)}) THEN tsc.transferId END)"

    def _failed(self):
        return f"COUNT(DISTINCT CASE WHEN tsc.transferStateId IN ({_in(self.fail)}) THEN tsc.transferId END)"

    def _finished(self):
        return f"COUNT(DISTINCT CASE WHEN tsc.transferStateId IN ({_in(self.final)}) THEN tsc.transferId END)"

    def _pct(self):
        # NULL (not 0) when nothing finished: "no data" must never read as "0 % failures"
        return f"100.0 * {self._failed()} / NULLIF({self._finished()}, 0)"

    # ---- Event 1: failure rate -------------------------------------------
    def failure_summary(self, time_filter, min_finished=0):
        having = f"\nHAVING {self._finished()} >= {int(min_finished)}" if min_finished else ""
        return f"""SELECT
  {self._completed()} AS completed,
  {self._failed()} AS failed,
  {self._pct()} AS failure_pct
FROM transferStateChange tsc
WHERE {time_filter}
  AND tsc.transferStateId IN ({_in(self.final)}){having}"""

    def failure_pct_only(self, time_filter, min_finished=0):
        having = f"\nHAVING {self._finished()} >= {int(min_finished)}" if min_finished else ""
        return f"""SELECT
  {self._pct()} AS failure_pct
FROM transferStateChange tsc
WHERE {time_filter}
  AND tsc.transferStateId IN ({_in(self.final)}){having}"""

    def failure_by_corridor(self, time_filter, min_finished=0, pct_only=False):
        having = f"\nHAVING {self._finished()} >= {int(min_finished)}" if min_finished else ""
        cols = (f"  {self._pct()} AS failure_pct" if pct_only else
                f"  {self._completed()} AS completed,\n  {self._failed()} AS failed,\n  {self._pct()} AS failure_pct")
        return f"""SELECT
  pa.name AS payer,
  pb.name AS payee,
{cols}
FROM transferStateChange tsc
{self.parties_join()}
WHERE {time_filter}
  AND tsc.transferStateId IN ({_in(self.final)})
GROUP BY pa.name, pb.name{having}
ORDER BY failure_pct DESC"""

    def outcomes_per_minute(self, group_expr):
        return f"""SELECT
  {group_expr},
  {self._completed()} AS "Completed",
  {self._failed()} AS "Failed"
FROM transferStateChange tsc
WHERE $__timeFilter(tsc.createdDate)
  AND tsc.transferStateId IN ({_in(self.final)})
GROUP BY 1
ORDER BY 1"""

    def failure_pct_per_minute(self, group_expr, baseline_pct, threshold_pct):
        base = f",\n  {baseline_pct:.3f} AS \"Baseline\"" if baseline_pct is not None else ""
        return f"""SELECT
  {group_expr},
  {self._pct()} AS "Failure %"{base},
  {threshold_pct:.3f} AS "Alert threshold"
FROM transferStateChange tsc
WHERE $__timeFilter(tsc.createdDate)
  AND tsc.transferStateId IN ({_in(self.final)})
GROUP BY 1
ORDER BY 1"""

    def failures_by_error(self, time_filter):
        return f"""SELECT
  COALESCE(te.errorCode, 0) AS error_code,
  COALESCE(MAX(te.errorDescription), MAX(tsc.reason), 'no error record') AS description,
  COUNT(DISTINCT tsc.transferId) AS transfers,
  COUNT(DISTINCT pa.name) AS payers,
  COUNT(DISTINCT pb.name) AS payees
FROM transferStateChange tsc
{self.parties_join()}
LEFT JOIN transferError te ON te.transferId = tsc.transferId
WHERE {time_filter}
  AND tsc.transferStateId IN ({_in(self.fail)})
GROUP BY COALESCE(te.errorCode, 0)
ORDER BY transfers DESC"""

    def affected_transfers(self, time_filter, participant_filter=None, limit=500):
        pf = f"\n  AND (pa.name REGEXP {participant_filter} OR pb.name REGEXP {participant_filter})" if participant_filter else ""
        return f"""SELECT
  tsc.createdDate AS time,
  tsc.transferId AS transfer_id,
  pa.name AS payer,
  pb.name AS payee,
  t.amount AS amount,
  t.currencyId AS currency,
  tsc.transferStateId AS state,
  te.errorCode AS error_code,
  COALESCE(te.errorDescription, tsc.reason) AS reason
FROM transferStateChange tsc
JOIN transfer t ON t.transferId = tsc.transferId
{self.parties_join()}
LEFT JOIN transferError te ON te.transferId = tsc.transferId
WHERE {time_filter}
  AND tsc.transferStateId IN ({_in(self.fail)}){pf}
ORDER BY tsc.createdDate DESC
LIMIT {int(limit)}"""

    # ---- Event 2 cross-check: duration from the ledger (1 s resolution) ---
    def durations_by_corridor(self, time_filter, slow_seconds):
        return f"""SELECT
  pa.name AS payer,
  pb.name AS payee,
  COUNT(*) AS transfers,
  AVG(d.secs) AS avg_seconds,
  MAX(d.secs) AS max_seconds,
  SUM(CASE WHEN d.secs >= {int(slow_seconds)} THEN 1 ELSE 0 END) AS slow_transfers
FROM (
  SELECT tsc.transferId AS transferId,
         TIMESTAMPDIFF(SECOND, MIN(rp.createdDate), MAX(tsc.createdDate)) AS secs
  FROM transferStateChange tsc
  JOIN transferStateChange rp ON rp.transferId = tsc.transferId AND rp.transferStateId = 'RECEIVED_PREPARE'
  WHERE {time_filter}
    AND tsc.transferStateId = 'COMMITTED'
  GROUP BY tsc.transferId
) d
{self.parties_join(alias="d")}
GROUP BY pa.name, pb.name
ORDER BY avg_seconds DESC"""

    # ---- monitoring health -------------------------------------------------
    def finished_count(self, time_filter):
        return f"""SELECT
  {self._finished()} AS finished
FROM transferStateChange tsc
WHERE {time_filter}
  AND tsc.transferStateId IN ({_in(self.final)})"""

    @staticmethod
    def last_activity():
        return "SELECT MAX(createdDate) AS last_state_change FROM transferStateChange"

    @staticmethod
    def clock_check():
        return ("SELECT NOW() AS db_now, UTC_TIMESTAMP() AS db_utc, "
                "(SELECT MAX(createdDate) FROM transferStateChange) AS last_state_change")

    REQUIRED_TABLES = ["transferStateChange", "transferError", "transferParticipant",
                       "transferParticipantRoleType", "participantCurrency", "participant", "transfer",
                       "participantPosition", "participantLimit", "participantLimitType", "ledgerAccountType"]

    @classmethod
    def tables_present(cls):
        return ("SELECT table_name AS table_name FROM information_schema.tables "
                f"WHERE table_schema = DATABASE() AND table_name IN ({_in(cls.REQUIRED_TABLES)})")

    @staticmethod
    def participants():
        return "SELECT name AS __text, name AS __value FROM participant WHERE name <> 'Hub' AND isActive = 1 ORDER BY name"

    # ---- Challenge 2: participant liquidity -------------------------------
    @staticmethod
    def participant_liquidity(time_filter=None, participants=None, currencies=None):
        filters = []
        if participants:
            filters.append(f"p.name IN ({_in(participants)})")
        if currencies:
            filters.append(f"pc.currencyId IN ({_in(currencies)})")
        where = " AND ".join(["p.name <> 'Hub'", "p.isActive = 1"] + filters)
        return f"""SELECT
  p.name AS participant, pc.currencyId AS currency,
  pp.value AS position_value, COALESCE(pp.reservedValue, 0) AS reserved_value,
  COALESCE(pp.value, 0) + COALESCE(pp.reservedValue, 0) AS effective_position,
  ndc.value AS ndc,
  CASE WHEN sa.value IS NULL THEN NULL ELSE -1 * sa.value END AS liquidity_cover,
  CASE WHEN ndc.value IS NULL OR sa.value IS NULL THEN NULL
       ELSE LEAST(ndc.value, -1 * sa.value) END AS effective_limit,
  CASE WHEN ndc.value IS NULL OR sa.value IS NULL THEN 'NO_DATA'
       WHEN ndc.value <= -1 * sa.value THEN 'NET_DEBIT_CAP'
       ELSE 'SETTLEMENT' END AS binding_limit,
  CASE WHEN ndc.value IS NULL OR sa.value IS NULL THEN NULL
       ELSE LEAST(ndc.value, -1 * sa.value) -
            (COALESCE(pp.value, 0) + COALESCE(pp.reservedValue, 0)) END AS headroom,
  CASE WHEN ndc.value IS NULL OR sa.value IS NULL THEN NULL
       ELSE 100.0 * (COALESCE(pp.value, 0) + COALESCE(pp.reservedValue, 0)) /
            NULLIF(LEAST(ndc.value, -1 * sa.value), 0) END AS utilisation_pct,
  pp.changedDate AS changed_date
FROM participant p
JOIN participantCurrency pc ON pc.participantId = p.participantId
JOIN ledgerAccountType poslat ON poslat.ledgerAccountTypeId = pc.ledgerAccountTypeId
  AND poslat.name = 'POSITION'
LEFT JOIN participantPosition pp ON pp.participantCurrencyId = pc.participantCurrencyId
LEFT JOIN participantLimitType plt ON plt.name = 'NET_DEBIT_CAP'
LEFT JOIN participantLimit ndc ON ndc.participantCurrencyId = pc.participantCurrencyId
  AND ndc.participantLimitTypeId = plt.participantLimitTypeId
LEFT JOIN participantPosition sa ON sa.participantCurrencyId = (
  SELECT spc.participantCurrencyId
  FROM participantCurrency spc
  JOIN ledgerAccountType setlat ON setlat.ledgerAccountTypeId = spc.ledgerAccountTypeId
  WHERE spc.participantId = p.participantId
    AND spc.currencyId = pc.currencyId
    AND setlat.name = 'SETTLEMENT'
  LIMIT 1
)
WHERE {where}"""

    @staticmethod
    def participant_liquidity_alert(warning_pct, min_headroom=None, participants=None, currencies=None):
        liquidity = Sql.participant_liquidity(participants=participants, currencies=currencies)
        alert_value = "utilisation_pct"
        if min_headroom is not None:
            alert_value = (f"CASE WHEN headroom <= {float(min_headroom)} THEN {float(warning_pct) + 0.001} "
                           "ELSE utilisation_pct END")
        return f"""SELECT
  NOW() AS time,
  CONCAT(participant, ' / ', currency) AS metric,
  participant,
  currency,
  binding_limit,
  {alert_value} AS value
FROM ({liquidity}) participant_liquidity
WHERE utilisation_pct IS NOT NULL"""

    @staticmethod
    def participant_stuck(time_filter, stuck_seconds, participant_filter=None):
        pf = "\n  AND pb.name = '" + participant_filter.replace("'", "''") + "'" if participant_filter else ""
        return f"""SELECT
  pb.name AS payee,
  COUNT(DISTINCT s.transferId) AS stuck_transfers
FROM (
  SELECT transferId, transferStateId, createdDate
  FROM transferStateChange s1
  WHERE transferStateChangeId = (
    SELECT MAX(s2.transferStateChangeId)
    FROM transferStateChange s2
    WHERE s2.transferId = s1.transferId
  )
) s
JOIN transferParticipant tpb ON tpb.transferId = s.transferId
JOIN transferParticipantRoleType rb ON rb.transferParticipantRoleTypeId = tpb.transferParticipantRoleTypeId
  AND rb.name = 'PAYEE_DFSP'
JOIN participantCurrency pcb ON pcb.participantCurrencyId = tpb.participantCurrencyId
JOIN participant pb ON pb.participantId = pcb.participantId
WHERE s.transferStateId = 'RESERVED'
  AND s.createdDate <= NOW() - INTERVAL {int(stuck_seconds)} SECOND{pf}
GROUP BY pb.name
ORDER BY stuck_transfers DESC"""

    @staticmethod
    def participant_stuck_alert(stuck_seconds):
        query = Sql.participant_stuck("", stuck_seconds)
        return f"""SELECT
  NOW() AS time,
  payee AS metric,
  payee AS participant,
  stuck_transfers AS value
FROM ({query}) participant_stuck"""

    @staticmethod
    def participant_expiries(time_filter, participant_filter=None):
        pf = "\n  AND pb.name = '" + participant_filter.replace("'", "''") + "'" if participant_filter else ""
        return f"""SELECT pb.name AS payee, COUNT(DISTINCT s.transferId) AS expiries
FROM transferStateChange s
JOIN transferParticipant tpb ON tpb.transferId = s.transferId
JOIN transferParticipantRoleType rb ON rb.transferParticipantRoleTypeId = tpb.transferParticipantRoleTypeId
  AND rb.name = 'PAYEE_DFSP'
JOIN participantCurrency pcb ON pcb.participantCurrencyId = tpb.participantCurrencyId
JOIN participant pb ON pb.participantId = pcb.participantId
LEFT JOIN transferError te ON te.transferId = s.transferId
WHERE {time_filter}
  AND s.transferStateId IN ('EXPIRED_RESERVED', 'EXPIRED_PREPARED')
  AND COALESCE(te.errorCode, 0) IN (0, 3303){pf}
GROUP BY pb.name
ORDER BY expiries DESC"""

    @staticmethod
    def participant_affected_transfers(time_filter, participant=None, limit=100):
        pf = ""
        if participant:
            safe = participant.replace("'", "''")
            if participant.startswith("^"):
                pf = f"\n  AND (pa.name REGEXP '{safe}' OR pb.name REGEXP '{safe}')"
            else:
                pf = f"\n  AND (pa.name = '{safe}' OR pb.name = '{safe}')"
        return f"""SELECT
  s.transferId AS transfer_id,
  CASE WHEN pa.name = '{(participant or '').replace("'", "''")}' THEN 'payer' ELSE 'payee' END AS role,
  t.amount AS amount, t.currencyId AS currency,
  s.transferStateId AS state, te.errorCode AS error_code,
  TIMESTAMPDIFF(SECOND, s.createdDate, NOW()) AS age_seconds
FROM (
  SELECT transferId, transferStateId, createdDate
  FROM transferStateChange s1
  WHERE transferStateChangeId = (
    SELECT MAX(s2.transferStateChangeId)
    FROM transferStateChange s2
    WHERE s2.transferId = s1.transferId
  )
) s
JOIN transfer t ON t.transferId = s.transferId
JOIN transferParticipant tpa ON tpa.transferId = s.transferId
JOIN transferParticipantRoleType ra ON ra.transferParticipantRoleTypeId = tpa.transferParticipantRoleTypeId
  AND ra.name = 'PAYER_DFSP'
JOIN participantCurrency pca ON pca.participantCurrencyId = tpa.participantCurrencyId
JOIN participant pa ON pa.participantId = pca.participantId
JOIN transferParticipant tpb ON tpb.transferId = s.transferId
JOIN transferParticipantRoleType rb ON rb.transferParticipantRoleTypeId = tpb.transferParticipantRoleTypeId
  AND rb.name = 'PAYEE_DFSP'
JOIN participantCurrency pcb ON pcb.participantCurrencyId = tpb.participantCurrencyId
JOIN participant pb ON pb.participantId = pcb.participantId
LEFT JOIN transferError te ON te.transferId = s.transferId
WHERE s.createdDate >= NOW() - INTERVAL 60 MINUTE
  AND s.transferStateId IN ('RESERVED', 'EXPIRED_RESERVED', 'EXPIRED_PREPARED', 'ABORTED_REJECTED', 'ABORTED_ERROR'){pf}
ORDER BY s.createdDate DESC
LIMIT {int(limit)}"""


class Prom:
    """PromQL builders. Mojaloop histograms are in seconds (prom-client timers;
    transfer legs observe seconds). Default buckets: 0.01 0.05 0.1 0.5 1 2 5 s."""

    def __init__(self, metrics, service_impact=None):
        self.m = metrics
        self.impact = service_impact or {"enabled": False, "components": [], "istio": {"enabled": False}}

    def legs(self):
        return {item["name"]: item["metric"] for item in self.m["latency_legs"]}

    @staticmethod
    def with_leg(expr, leg):
        return f'label_replace(({expr}), "leg", "{leg}", "", "")'

    def leg_quantile(self, leg, q, window):
        metric = self.legs()[leg]
        expr = (f"histogram_quantile({q}, sum by (le)"
                f'(rate({metric}_bucket{{success="true"}}[{window}])))')
        return self.with_leg(expr, leg)

    def leg_quantile_over(self, leg, q, window):
        """Quantile of all successful samples in the window, for a leg baseline."""
        metric = self.legs()[leg]
        expr = (f"histogram_quantile({q}, sum by (le)"
                f'(increase({metric}_bucket{{success="true"}}[{window}])))')
        return self.with_leg(expr, leg)

    def quantiles_by_leg(self, q, window):
        return "\nor ".join(self.leg_quantile(leg, q, window) for leg in self.legs())

    def samples(self, window, leg="prepare"):
        metric = self.legs()[leg]
        return f'sum(increase({metric}_count{{success="true"}}[{window}]))'

    def requests_rate(self, window="1m"):
        return f"sum(rate({self.m['transfer_requests']}_count[{window}]))"

    @staticmethod
    def _avg(metric, window, by=""):
        b = f" by ({by})" if by else ""
        numerator = f"sum{b}(rate({metric}_sum[{window}]))"
        denominator = f"sum{b}(rate({metric}_count[{window}]))"
        return f"({numerator} / ({denominator} > 0))"

    @staticmethod
    def _avg_over(metric, window, by=""):
        b = f" by ({by})" if by else ""
        numerator = f"sum{b}(increase({metric}_sum[{window}]))"
        denominator = f"sum{b}(increase({metric}_count[{window}]))"
        return f"({numerator} / ({denominator} > 0))"

    def phase_avg(self, phase, window):
        return self._avg(self.m["phases"][phase], window)

    def phase_avg_over(self, phase, window):
        return self._avg_over(self.m["phases"][phase], window)

    def phases_labelled(self, window):
        """All phases in one vector, labelled phase="<name>"."""
        return "\nor ".join(
            f'label_replace({self.phase_avg(p, window)}, "phase", "{p}", "", "")'
            for p in self.m.get("phases", {}))

    def phase_slowdown(self, window, baselines, min_seconds):
        """Ratio of each phase's current average to its baseline, only where the
        phase is slower than min_seconds (avoids flagging noise on tiny values)."""
        terms = []
        for p, base in baselines.items():
            if not base or p not in self.m["phases"]:
                continue
            a = self.phase_avg(p, window)
            terms.append(f'label_replace(({a} / {base:.6f}) and ({a} > {min_seconds}), "phase", "{p}", "", "")')
        return "\nor ".join(terms)

    def phase_errors_labelled(self, window="1m"):
        return "\nor ".join(
            f'label_replace(sum(rate({m}_count{{success="false"}}[{window}])), "phase", "{p}", "", "")'
            for p, m in self.m.get("phases", {}).items())

    def callback_avg_by_dest(self, window, min_attempts=None):
        avg = self._avg(self.m["callback_delivery"], window, "dest")
        if min_attempts is None:
            return avg
        total = f"sum by (dest)(increase({self.m['callback_delivery']}_count[{window}]))"
        return f"({avg}) and on (dest) ({total} >= {int(min_attempts)})"

    def callback_failure_pct(self, window, min_attempts):
        total = f"sum by (dest)(increase({self.m['callback_delivery']}_count[{window}]))"
        failed = (f"sum by (dest)(increase({self.m['callback_delivery']}_count"
                  f'{{success="false"}}[{window}]))')
        pct = f"((100 * {failed} / ({total} > 0)) or on (dest) (0 * {total}))"
        return f"{pct} and on (dest) ({total} >= {int(min_attempts)})"

    def callback_status(self, window, failure_threshold):
        total = f"sum by (dest)(increase({self.m['callback_delivery']}_count[{window}]))"
        failed = (f"sum by (dest)(increase({self.m['callback_delivery']}_count"
                  f'{{success="false"}}[{window}]))')
        pct = f"((100 * {failed} / ({total} > 0)) or on (dest) (0 * {total}))"
        responding = f"({total} > 0) and on (dest) ({pct} < {float(failure_threshold)})"
        not_responding = f"({total} > 0) and on (dest) ({pct} >= {float(failure_threshold)})"
        return "\nor ".join((
            f'label_replace({responding}, "status", "Responding", "", "")',
            f'label_replace({not_responding}, "status", "Not responding", "", "")',
            f'label_replace(({total} == 0), "status", "NO TRAFFIC", "", "")',
        ))

    def participant_metrics(self):
        return [
            ("Position", "hub_participant_position"),
            ("Reserved", "hub_participant_reserved"),
            ("NDC", "hub_participant_ndc"),
            ("Settlement balance", "hub_participant_settlement"),
            ("Liquidity cover", "hub_participant_liquidity_cover"),
            ("Effective limit", "hub_participant_effective_limit"),
            ("Headroom", "hub_participant_headroom"),
            ("Utilisation %", "hub_participant_utilisation_pct"),
        ]

    def participant_utilisation_alert(self, warning_pct, min_headroom=None):
        del min_headroom
        return f"hub_participant_utilisation_pct > {float(warning_pct)}"

    @staticmethod
    def participant_watch_blind():
        return "(hub_admin_api_up == 0) or absent(hub_admin_api_up)"

    def callback_avg_over(self, window, by_dest=False, min_attempts=None):
        avg = self._avg_over(self.m["callback_delivery"], window, "dest" if by_dest else "")
        if not by_dest or min_attempts is None:
            return avg
        total = f"sum by (dest)(increase({self.m['callback_delivery']}_count[{window}]))"
        return f"({avg}) and on (dest) ({total} >= {int(min_attempts)})"

    def callback_slowdown(self, window, base, min_seconds, min_attempts=None):
        a = self.callback_avg_by_dest(window, min_attempts)
        return f"({a} / {base:.6f}) and ({a} > {min_seconds})"

    # ---- Challenge 3: service impact --------------------------------------
    @staticmethod
    def _promql_quote(value):
        return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")

    @staticmethod
    def _label(expr, name, value):
        value = Prom._promql_quote(value)
        return f'label_replace(({expr}), "{name}", "{value}", "", "")'

    @staticmethod
    def _label_from(expr, name, replacement, source, regex="(.*)"):
        replacement = Prom._promql_quote(replacement)
        source = Prom._promql_quote(source)
        regex = Prom._promql_quote(regex)
        return f'label_replace(({expr}), "{name}", "{replacement}", "{source}", "{regex}")'

    @staticmethod
    def _resource_label(component):
        return "deployment" if component["kind"] == "deployment" else "statefulset"

    def _resource_selector(self, metric, component):
        label = self._resource_label(component)
        ns = self._promql_quote(component["namespace"])
        name = self._promql_quote(component["name"])
        return f'{metric}{{namespace="{ns}", {label}="{name}"}}'

    def _resource(self, metric, component):
        label = self._resource_label(component)
        return f"max by (namespace, {label}) ({self._resource_selector(metric, component)})"

    def _health_labels(self, expr, component, flow):
        expr = self._label(expr, "component", component["name"])
        if flow:
            expr = self._label(expr, "flow", flow)
            component_flow = f'{component["name"]}|{flow}'
        else:
            component_flow = component["name"]
        expr = self._label(expr, "component_flow", component_flow)
        expr = self._label(expr, "namespace", component["namespace"])
        return self._label(expr, "runbook", component["runbook"])

    def _expected_components(self):
        if not self.impact.get("enabled"):
            return []
        return [component for component in self.impact.get("components", [])
                if component.get("expected", True)]

    def _component_ratio(self, component):
        kind_label = self._resource_label(component)
        available_metric = ("kube_deployment_status_replicas_available" if kind_label == "deployment"
                            else "kube_statefulset_status_replicas_ready")
        spec_metric = "kube_deployment_spec_replicas" if kind_label == "deployment" else "kube_statefulset_replicas"
        available = self._resource(available_metric, component)
        spec = self._resource(spec_metric, component)
        return f"({available} / on(namespace, {kind_label}) ({spec} > 0))", available, spec

    def _component_restart(self, component, flow, window):
        ns = self._promql_quote(component["namespace"])
        pod = self._promql_quote(component["name"])
        raw = (f'sum(increase(kube_pod_container_status_restarts_total'
               f'{{namespace="{ns}", pod=~"{pod}-.*"}}[{window}]))')
        return self._health_labels(raw, component, flow)

    def component_restarts(self, window=None, include_flows=True):
        """Restart increases, labelled once for every configured component/flow."""
        if not self.impact.get("enabled"):
            return ""
        window = window or self.impact["restart_window"]
        return "\nor ".join(
            self._component_restart(component, flow, window)
            for component in self._expected_components()
            for flow in (component["flows"] if include_flows else [None]))

    def _raw_component_states(self, window):
        namespaces = sorted({component["namespace"] for component in self._expected_components()})
        namespace_re = "|".join(self._promql_quote(value) for value in namespaces)
        pod_restarts = (f'increase(kube_pod_container_status_restarts_total'
                        f'{{namespace=~"{namespace_re}"}}[{window}])')
        rs_restarts = (
            f'sum by (namespace, owner_name) ({pod_restarts} * on(namespace, pod) group_left(owner_name) '
            f'kube_pod_owner{{namespace=~"{namespace_re}", owner_kind="ReplicaSet"}})')
        rs_restarts = self._label_from(rs_restarts, "replicaset", "$1", "owner_name")
        rs_owner = ('label_replace(kube_replicaset_owner{owner_kind="Deployment"}, '
                    '"deployment", "$1", "owner_name", "(.*)")')
        deployment_restarts = (
            f'sum by (namespace, deployment) ({rs_restarts} * on(namespace, replicaset) '
            f'group_left(deployment) {rs_owner})')
        stateful_restarts = (
            f'sum by (namespace, owner_name) ({pod_restarts} * on(namespace, pod) group_left(owner_name) '
            f'kube_pod_owner{{namespace=~"{namespace_re}", owner_kind="StatefulSet"}})')
        stateful_restarts = self._label_from(stateful_restarts, "statefulset", "$1", "owner_name")
        stateful_restarts = f"sum by (namespace, statefulset) ({stateful_restarts})"

        result = {}
        for kind, available_metric, spec_metric, restarts in (
                ("deployment", "kube_deployment_status_replicas_available",
                 "kube_deployment_spec_replicas", deployment_restarts),
                ("statefulset", "kube_statefulset_status_replicas_ready",
                 "kube_statefulset_replicas", stateful_restarts)):
            label = kind
            available = f'max by (namespace, {label}) ({available_metric}{{namespace=~"{namespace_re}"}})'
            spec = f'max by (namespace, {label}) ({spec_metric}{{namespace=~"{namespace_re}"}})'
            ratio = f"({available} / on(namespace, {label}) ({spec} > 0))"
            restart_match = f"({restarts} > 0)"
            up = f"(({ratio} == 1) unless on(namespace, {label}) {restart_match})"
            degraded = (f"(({ratio} > 0 and {ratio} < 1) unless on(namespace, {label}) "
                        f"{restart_match})")
            restarting = f"(({ratio} > 0) and on(namespace, {label}) {restart_match})"
            down = f"({ratio} == 0)"
            result[kind] = {
                "UP": self._label(f"({up}) * 0 + 1", "status", "UP"),
                "DEGRADED": self._label(f"({degraded}) * 0 + 2", "status", "DEGRADED"),
                "RESTARTING": self._label(f"({restarting}) * 0 + 3", "status", "RESTARTING"),
                "DOWN": self._label(f"({down}) * 0 + 4", "status", "DOWN"),
            }
        return result

    def _mapped_component_states(self, raw_states, flow, only_status=None):
        terms = []
        components = self._expected_components()
        groups = {}
        for component in components:
            if flow is not None and flow not in component["flows"]:
                continue
            groups.setdefault(component["kind"], []).append(component)
        for kind, group in groups.items():
            resource_label = self._resource_label(group[0])
            names = "|".join(self._promql_quote(component["name"]) for component in group)
            namespace = "|".join(sorted({component["namespace"] for component in group}))
            selector_metric = ("kube_deployment_spec_replicas" if kind == "deployment"
                               else "kube_statefulset_replicas")
            selector = (f'{selector_metric}{{namespace=~"{namespace}", '
                        f'{resource_label}=~"({names})"}}')
            for status, expr in raw_states[kind].items():
                if only_status is not None and status != only_status:
                    continue
                mapped = f"({expr}) and on(namespace, {resource_label}) {selector}"
                mapped = self._label_from(mapped, "component", "$1", resource_label)
                if flow:
                    mapped = self._label(mapped, "flow", flow)
                    mapped = self._label_from(mapped, "component_flow", f"$1|{flow}", "component")
                else:
                    mapped = self._label_from(mapped, "component_flow", "$1", "component")
                mapped = self._label_from(mapped, "runbook", "$1", "component")
                terms.append(mapped)
        for component in components:
            if (flow is not None and flow not in component["flows"]) or only_status not in (None, "NO DATA"):
                continue
            label = self._resource_label(component)
            available_metric = ("kube_deployment_status_replicas_available" if label == "deployment"
                                else "kube_statefulset_status_replicas_ready")
            spec_metric = "kube_deployment_spec_replicas" if label == "deployment" else "kube_statefulset_replicas"
            spec = self._resource(spec_metric, component)
            missing_spec = f"absent({self._resource_selector(spec_metric, component)}) * 0 + 5"
            missing_available = (
                f'absent({self._resource_selector(available_metric, component)}) '
                f'and on(namespace, {label}) ({spec} > 0)')
            for missing in (missing_spec, f"({missing_available}) * 0 + 5"):
                labelled = self._health_labels(missing, component, flow)
                terms.append(self._label(labelled, "status", "NO DATA"))
        return terms

    def component_state(self, window=None, only_status=None, flow=None, include_flows=True):
        """Replica/restart state. Numeric value ranks UP < DEGRADED < RESTARTING < DOWN < NO DATA."""
        if not self.impact.get("enabled"):
            return ""
        window = window or self.impact["restart_window"]
        raw_states = self._raw_component_states(window)
        if flow:
            flows = [flow]
        elif include_flows:
            flows = ("discovery", "agreement", "transfer", "settlement")
        else:
            flows = [None]
        terms = [term for name in flows for term in self._mapped_component_states(raw_states, name, only_status)]
        if not terms:
            return ""
        if only_status is not None:
            return "\nor ".join(terms)
        return f"topk by (component_flow) (1, {' or '.join(terms)})"

    def component_availability(self, include_flows=True):
        if not self.impact.get("enabled"):
            return ""
        terms = []
        flows = ("discovery", "agreement", "transfer", "settlement") if include_flows else (None,)
        for flow in flows:
            for kind in ("deployment", "statefulset"):
                components = [item for item in self._expected_components()
                              if item["kind"] == kind and (flow is None or flow in item["flows"])]
                if not components:
                    continue
                label = self._resource_label(components[0])
                names = "|".join(self._promql_quote(item["name"]) for item in components)
                namespaces = "|".join(sorted({item["namespace"] for item in components}))
                available_metric = ("kube_deployment_status_replicas_available" if kind == "deployment"
                                    else "kube_statefulset_status_replicas_ready")
                spec_metric = "kube_deployment_spec_replicas" if kind == "deployment" else "kube_statefulset_replicas"
                available = (f'max by (namespace, {label}) ({available_metric}'
                             f'{{namespace=~"{namespaces}", {label}=~"({names})"}})')
                spec = (f'max by (namespace, {label}) ({spec_metric}'
                        f'{{namespace=~"{namespaces}", {label}=~"({names})"}})')
                expr = f"({available} and on(namespace, {label}) ({spec} > 0))"
                expr = self._label_from(expr, "component", "$1", label)
                if flow:
                    expr = self._label(expr, "flow", flow)
                    expr = self._label_from(expr, "component_flow", f"$1|{flow}", "component")
                else:
                    expr = self._label_from(expr, "component_flow", "$1", "component")
                expr = self._label_from(expr, "runbook", "$1", "component")
                terms.append(expr)
        return "\nor ".join(terms)

    def component_spec(self, include_flows=True):
        if not self.impact.get("enabled"):
            return ""
        terms = []
        flows = ("discovery", "agreement", "transfer", "settlement") if include_flows else (None,)
        for flow in flows:
            for kind in ("deployment", "statefulset"):
                components = [item for item in self._expected_components()
                              if item["kind"] == kind and (flow is None or flow in item["flows"])]
                if not components:
                    continue
                label = self._resource_label(components[0])
                names = "|".join(self._promql_quote(item["name"]) for item in components)
                namespaces = "|".join(sorted({item["namespace"] for item in components}))
                spec_metric = "kube_deployment_spec_replicas" if kind == "deployment" else "kube_statefulset_replicas"
                spec = (f'max by (namespace, {label}) ({spec_metric}'
                        f'{{namespace=~"{namespaces}", {label}=~"({names})"}})')
                expr = f"({spec} and on(namespace, {label}) ({spec} > 0))"
                expr = self._label_from(expr, "component", "$1", label)
                if flow:
                    expr = self._label(expr, "flow", flow)
                    expr = self._label_from(expr, "component_flow", f"$1|{flow}", "component")
                else:
                    expr = self._label_from(expr, "component_flow", "$1", "component")
                expr = self._label_from(expr, "runbook", "$1", "component")
                terms.append(expr)
        return "\nor ".join(terms)

    def component_flow_map(self):
        terms = []
        for component in self._expected_components():
            expr = self._health_labels("vector(1)", component, None)
            expr = self._label(expr, "flows", ", ".join(component["flows"]))
            expr = self._label(expr, "mapping_status", component["mapping_status"])
            expr = self._label(expr, "severity", component["severity"])
            terms.append(expr)
        return "\nor ".join(terms)

    def flow_status(self, flow, window=None):
        state = self.component_state(window, flow=flow)
        if not state:
            return ""
        return f"max by (flow) ({state})"

    def istio_p95(self, workload, quantile, window, over=False):
        op = "increase" if over else "rate"
        ns = self._promql_quote(self.impact["istio"].get("namespace", "mojaloop"))
        name = self._promql_quote(workload)
        buckets = (f' sum by (destination_workload, le) ({op}'
                   f'(istio_request_duration_milliseconds_bucket{{destination_workload_namespace="{ns}", '
                   f'destination_workload="{name}"}}[{window}]))')
        return f"(histogram_quantile({float(quantile)}, {buckets}) / 1000)"

    def istio_5xx_pct(self, window="5m", workload=None):
        ns = self._promql_quote(self.impact["istio"].get("namespace", "mojaloop"))
        service_filter = ""
        if workload:
            service_filter = f', destination_workload="{self._promql_quote(workload)}"'
        all_requests = (f'sum by (destination_workload) (rate(istio_requests_total'
                        f'{{destination_workload_namespace="{ns}"{service_filter}}}[{window}]))')
        failures = (f'sum by (destination_workload) (rate(istio_requests_total'
                    f'{{destination_workload_namespace="{ns}", response_code=~"5.."{service_filter}}}[{window}]))')
        return (f"((100 * {failures} / ({all_requests} > 0)) "
                f'or on(destination_workload) ((0 * {all_requests}) and ({all_requests} > 0)))')

    def callback_slowdown_by_dest(self, window, baselines, factor, min_seconds, min_attempts):
        terms = []
        for dest, base in baselines.items():
            avg = self.callback_avg_by_dest(window, min_attempts)
            filtered = f'({avg} and on(dest) (label_replace(vector(1), "dest", "{self._promql_quote(dest)}", "", "")))'
            ratio = f"(({filtered} / {float(base):.6f}) and ({filtered} > {float(min_seconds)}) "
            ratio += f"and (({filtered} / {float(base):.6f}) > {float(factor)}))"
            component = self.impact.get("latency_sources", {}).get("callback_component")
            terms.append(self._latency_candidate(ratio, dest, "DFSP callback", component))
        return "\nor ".join(terms)

    def _latency_candidate(self, ratio, source, source_type, component):
        if not component:
            return ""
        candidate = self._label(ratio, "source", source)
        candidate = self._label(candidate, "source_type", source_type)
        candidate = self._label(candidate, "component", component)
        state = f"topk by (component) (1, {self.component_state()})"
        return (f"({candidate} + on(component) group_left(status) "
                f"(0 * {state}))")

    def probable_sources(self, window, phase_baselines, callback_baselines, service_baselines,
                         factor, min_seconds, min_attempts, quantile=0.95):
        if not self.impact.get("enabled"):
            return ""
        terms = []
        phase_components = self.impact.get("latency_sources", {}).get("phases", {})
        for phase, base in phase_baselines.items():
            if phase not in self.m.get("phases", {}) or phase not in phase_components or not base:
                continue
            avg = self.phase_avg(phase, window)
            ratio = (f"(({avg} / {float(base):.6f}) and ({avg} > {float(min_seconds)}) "
                     f"and (({avg} / {float(base):.6f}) > {float(factor)}))")
            terms.append(self._latency_candidate(ratio, phase, "phase", phase_components[phase]))

        for term in self.callback_slowdown_by_dest(
                window, callback_baselines, factor, min_seconds, min_attempts).split("\nor "):
            if term:
                terms.append(term)

        istio = self.impact.get("istio", {})
        if istio.get("enabled"):
            for item in istio.get("workloads", []):
                name = item["name"]
                base = service_baselines.get(name)
                if not base:
                    continue
                p95 = self.istio_p95(name, quantile, window)
                ratio = (f"(({p95} / {float(base):.6f}) and ({p95} > {float(min_seconds)}) "
                         f"and (({p95} / {float(base):.6f}) > {float(factor)}))")
                terms.append(self._latency_candidate(ratio, name, "service", item["component"]))
        return f"topk(10, {' or '.join(terms)})" if terms else ""

    def all_metric_names(self):
        names = {self.m["callback_delivery"], self.m["transfer_requests"]}
        names.update(self.legs().values())
        names.update(self.m.get("phases", {}).values())
        return sorted(names)
