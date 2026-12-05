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
    tx_transfer observes ms / 1000). Default buckets: 0.01 0.05 0.1 0.5 1 2 5 s."""

    def __init__(self, metrics):
        self.m = metrics

    def quantile(self, q, window, success_only=True):
        sel = '{success="true"}' if success_only else ""
        return (f"histogram_quantile({q}, sum by (le)"
                f"(rate({self.m['transfer_e2e']}_bucket{sel}[{window}])))")

    def quantile_over(self, q, window):
        """Quantile of all samples in the whole window (for the baseline)."""
        return (f"histogram_quantile({q}, sum by (le)"
                f"(increase({self.m['transfer_e2e']}_bucket{{success=\"true\"}}[{window}])))")

    def samples(self, window):
        return f'sum(increase({self.m["transfer_e2e"]}_count{{success="true"}}[{window}]))'

    def requests_rate(self, window="1m"):
        return f"sum(rate({self.m['transfer_requests']}_count[{window}]))"

    @staticmethod
    def _avg(metric, window, by=""):
        b = f" by ({by})" if by else ""
        return f"(sum{b}(rate({metric}_sum[{window}])) / sum{b}(rate({metric}_count[{window}])))"

    @staticmethod
    def _avg_over(metric, window, by=""):
        b = f" by ({by})" if by else ""
        return f"(sum{b}(increase({metric}_sum[{window}])) / sum{b}(increase({metric}_count[{window}])))"

    def phase_avg(self, phase, window):
        return self._avg(self.m["phases"][phase], window)

    def phase_avg_over(self, phase, window):
        return self._avg_over(self.m["phases"][phase], window)

    def phases_labelled(self, window):
        """All phases in one vector, labelled phase="<name>"."""
        return "\nor ".join(
            f'label_replace({self.phase_avg(p, window)}, "phase", "{p}", "", "")'
            for p in self.m["phases"])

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
            for p, m in self.m["phases"].items())

    def callback_avg_by_dest(self, window):
        return self._avg(self.m["callback_delivery"], window, "dest")

    def callback_failure_pct(self, window, min_attempts):
        total = f"sum by (dest)(increase({self.m['callback_delivery']}_count[{window}]))"
        failed = (f"sum by (dest)(increase({self.m['callback_delivery']}_count"
                  f'{{success="false"}}[{window}]))')
        return (f"(100 * {failed} / {total}) "
                f"and on (dest) ({total} >= {int(min_attempts)})")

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

    def callback_avg_over(self, window, by_dest=False):
        return self._avg_over(self.m["callback_delivery"], window, "dest" if by_dest else "")

    def callback_slowdown(self, window, base, min_seconds):
        a = self.callback_avg_by_dest(window)
        return f"({a} / {base:.6f}) and ({a} > {min_seconds})"

    def all_metric_names(self):
        names = {self.m["transfer_e2e"], self.m["callback_delivery"], self.m["transfer_requests"]}
        names |= set(self.m["phases"].values())
        return sorted(names)
