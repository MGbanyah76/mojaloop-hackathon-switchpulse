"""Builds the Grafana dashboard, alert rules and contact point from config + baseline."""
import json
import os

from .queries import Prom, Sql

FAIL_PCT_PANEL = "Failure rate per minute vs baseline and threshold"
CORRIDOR_PANEL = "Failure rate by corridor (payer → payee)"
P95_PANEL = "Transfer time by leg vs baseline and threshold"
PHASE_PANEL = "Slowdown by phase (× its own baseline)"
PHASE_ABS_PANEL = "Time spent per phase"
DFSP_PANEL = "DFSP response time to hub callbacks"
BLIND_PANEL = "Last transfer recorded by the hub"
AFFECTED_PANEL = "Affected transactions (failed)"
LIQUIDITY_PANEL = "Participant liquidity table"
LIQUIDITY_HISTORY_PANEL = "Participant utilisation % over time"
STUCK_PANEL = "Stuck reserved transfers per payee"
PARTICIPANT_AFFECTED_PANEL = "Affected transfers for selected participant"
PARTICIPANT_STATUS_PANEL = "Participant responsiveness status"
COMPONENT_HEALTH_PANEL = "Component health by flow"
FLOW_MAP_PANEL = "Service-to-flow map (configuration)"
PROBABLE_SOURCE_PANEL = "Probable sources by slowdown ratio"


class Renderer:
    def __init__(self, cfg, grafana_url=""):
        self.c = cfg
        self.sql = Sql(cfg["states"])
        self.prom = Prom(cfg["metrics"], cfg["service_impact"])
        self.url = (grafana_url or os.environ.get("GRAFANA_URL", "")).rstrip("/")
        g = cfg["grafana"]
        self.PROM = {"type": "prometheus", "uid": g["prometheus_uid"]}
        self.SQL = {"type": "mysql", "uid": g.get("mysql_uid", "")}
        self._id = 0
        self.panel_ids = {}

    # ================================================================ helpers
    def _nid(self):
        self._id += 1
        return self._id

    def _prom_t(self, expr, legend="__auto", ref="A", instant=False, fmt=None):
        t = {"datasource": self.PROM, "refId": ref, "expr": expr, "legendFormat": legend,
             "range": not instant, "instant": instant, "editorMode": "code"}
        if fmt:
            t["format"] = fmt
        return t

    def _sql_t(self, q, ref="A", fmt="table"):
        return {"datasource": self.SQL, "refId": ref, "rawSql": q, "format": fmt,
                "rawQuery": True, "editorMode": "code"}

    @staticmethod
    def _th(*steps, base="green"):
        s = [{"color": base, "value": None}]
        s += [{"color": c, "value": v} for c, v in steps]
        return {"mode": "absolute", "steps": s}

    def _panel(self, ptype, title, gp, targets, desc, ds, unit=None, th=None, overrides=None,
               options=None, custom=None, extra_defaults=None, **extra):
        defaults = {"noValue": "NO DATA"}
        if unit:
            defaults["unit"] = unit
        if th:
            defaults["thresholds"] = th
        if custom:
            defaults["custom"] = custom
        defaults.update(extra_defaults or {})
        pid = self._nid()
        self.panel_ids[title] = pid
        p = {"type": ptype, "id": pid, "title": title, "description": desc, "datasource": ds,
             "gridPos": dict(zip("xywh", gp)), "targets": targets,
             "fieldConfig": {"defaults": defaults, "overrides": overrides or []},
             "options": options or {}}
        p.update(extra)
        return p

    def _row(self, title, y):
        return {"type": "row", "id": self._nid(), "title": title, "collapsed": False,
                "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}, "panels": []}

    def _ledger_placeholder_row(self, y):
        panel = {
            "type": "text", "id": self._nid(), "title": "Central-ledger panels and alerts",
            "description": "Ledger-backed monitoring is disabled because the sandbox has no MySQL data source.",
            "gridPos": {"x": 0, "y": y + 1, "w": 24, "h": 5},
            "options": {"mode": "markdown", "content":
                        "This row will show transaction failure rates and counts, payer/payee corridors, "
                        "error codes, failed-transfer details, last ledger activity, ledger transfer duration, "
                        "participant liquidity and limits, stuck reserved transfers, and affected participant "
                        "transfers when a read-only central_ledger MySQL data source is available."}}
        return {"type": "row", "id": self._nid(),
                "title": "Needs central-ledger database (requested from facilitators)",
                "collapsed": True, "gridPos": {"x": 0, "y": y, "w": 24, "h": 1},
                "panels": [panel]}

    @staticmethod
    def _dashed(name, color):
        return {"matcher": {"id": "byName", "options": name}, "properties": [
            {"id": "custom.lineStyle", "value": {"fill": "dash", "dash": [10, 10]}},
            {"id": "color", "value": {"mode": "fixed", "fixedColor": color}},
            {"id": "custom.fillOpacity", "value": 0},
            {"id": "custom.lineWidth", "value": 2}]}

    TS = {"drawStyle": "line", "lineWidth": 2, "fillOpacity": 8, "showPoints": "never", "spanNulls": False}
    TS_OPTS = {"legend": {"displayMode": "list", "placement": "bottom", "showLegend": True},
               "tooltip": {"mode": "multi", "sort": "desc"}}

    def _stat_opts(self, graph=False):
        return {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
                "colorMode": "background", "graphMode": "area" if graph else "none",
                "textMode": "value", "justifyMode": "center"}

    @staticmethod
    def _health_mappings():
        return [{"type": "value", "options": {
            "1": {"text": "UP", "color": "green"},
            "2": {"text": "DEGRADED", "color": "orange"},
            "3": {"text": "RESTARTING", "color": "yellow"},
            "4": {"text": "DOWN", "color": "red"},
            "5": {"text": "NO DATA", "color": "dark-red"}}}]

    def _flow_map_markdown(self):
        flows = [("discovery", "Discovery"), ("agreement", "Agreement"),
                 ("transfer", "Transfer"), ("settlement", "Settlement")]
        rows = ["| Component | " + " | ".join(title for _, title in flows) + " | Mapping | State | Runbook |",
                "|---|" + "|".join("---:" for _ in flows) + "|---|---|---|"]
        base = self.c["service_impact"]["runbook_base_url"].rstrip("/")
        for component in self.c["service_impact"]["components"]:
            cells = ["●" if flow in component["flows"] else "" for flow, _ in flows]
            mapping = component["mapping_status"]
            state = "ignored (expected=false)" if not component["expected"] else "see health table"
            link = f"[runbook]({base}#{component['runbook']})"
            rows.append(f"| `{component['name']}` | " + " | ".join(cells) +
                        f" | {mapping} | {state} | {link} |")
        rows += ["", "Dependency dots show the configured proposal, not a live call graph. "
                 "Relationships marked `assumed` need facilitator/service-owner confirmation. "
                 "Live state is shown in the component table. Loki error counts are disabled pending fresh verification."]
        return "\n".join(rows)

    def _service_impact_row(self, panels, y):
        c, prom = self.c, self.prom
        impact = c["service_impact"]
        if not impact["enabled"]:
            return y

        panels.append(self._row("Challenge 3: Service impact and diagnostics", y)); y += 1
        flow_titles = {"discovery": "Discovery", "agreement": "Agreement",
                       "transfer": "Transfer", "settlement": "Settlement"}
        x = 0
        for index, flow in enumerate(("discovery", "agreement", "transfer", "settlement")):
            width = 6 if index < 3 else 6
            panels.append(self._panel(
                "stat", f"{flow_titles[flow]} flow status", (x, y, width, 4),
                [self._prom_t(prom.flow_status(flow, impact["restart_window"]), "worst state",
                              instant=True)],
                f"Worst expected component state for the {flow_titles[flow].lower()} flow. "
                "NO DATA is not healthy; the monitoring-blind rule reports missing kube-state-metrics.",
                self.PROM, th=self._th(("orange", 1.5), ("red", 3.5)),
                options=self._stat_opts(),
                extra_defaults={"mappings": self._health_mappings()}))
            x += width
        y += 4

        matrix_options = {
            "showHeader": True,
            "cellHeight": "sm",
        }
        runbook = impact["runbook_base_url"].rstrip("/")
        link_override = [{"matcher": {"id": "byName", "options": "runbook"},
                          "properties": [{"id": "links", "value": [
                              {"title": "Open runbook", "url": f"{runbook}#${{__value.text}}",
                               "targetBlank": True}]}]}]
        panels.append(self._panel(
            "table", COMPONENT_HEALTH_PANEL, (0, y, 24, 12),
            [self._prom_t(prom.component_state(impact["restart_window"], include_flows=False), "state_rank",
                          ref="A", instant=True, fmt="table"),
             self._prom_t(prom.component_availability(include_flows=False), "available", ref="B",
                          instant=True, fmt="table"),
             self._prom_t(prom.component_spec(include_flows=False), "desired", ref="C",
                          instant=True, fmt="table"),
             self._prom_t(prom.component_restarts(impact["restart_window"], include_flows=False), "restarts_10m",
                          ref="D", instant=True, fmt="table"),
             self._prom_t(prom.component_flow_map(), "flow_map", ref="E", instant=True, fmt="table")],
            "One row per expected component, with its configured flows and live health. The status includes deployment/StatefulSet "
            "replicas and restart increases over 10 minutes. Error-log counts are not used until the Loki "
            "signal is re-verified. Mapping status flags unconfirmed service relationships.",
            self.PROM, options=matrix_options, overrides=link_override,
            transformations=[{"id": "joinByField", "options": {"byField": "component_flow", "mode": "outer"}}]))
        y += 12

        panels.append(self._panel(
            "text", FLOW_MAP_PANEL, (0, y, 24, 13), [],
            "Configuration-derived component-to-flow dependency proposal. Dots are not live traffic evidence.",
            {"type": "grafana", "uid": "-- Grafana --"},
            options={"mode": "markdown", "content": self._flow_map_markdown()}))
        y += 13

        phase_targets = []
        if c["metrics"].get("phases"):
            phase_targets.append(self._prom_t(prom.phases_labelled("2m"), "{{phase}}", instant=False))
        callback_min = c["participant_watch"]["responsiveness"]["callback_min_attempts"]
        if phase_targets:
            panels.append(self._panel(
                "timeseries", "Latency breakdown by phase (seconds)", (0, y, 12, 8), phase_targets,
                "Configured phase averages in seconds. Denominators are guarded; absent traffic appears as NO DATA.",
                self.PROM, "s", custom=self.TS, options=self.TS_OPTS))
            callback_pos = (12, y, 12, 8)
        else:
            callback_pos = (0, y, 24, 8)
        panels.append(self._panel(
            "timeseries", "Callback latency by DFSP", callback_pos,
            [self._prom_t(prom.callback_avg_by_dest("2m", callback_min), "{{dest}}")],
            f"Callback delivery average by destination, gated at {callback_min} attempts.",
            self.PROM, "s", custom=self.TS, options=self.TS_OPTS))
        y += 8

        istio = impact.get("istio", {})
        if istio.get("enabled") and istio.get("workloads"):
            q = float(c["latency"]["quantile"])
            service_targets = [
                self._prom_t(prom.istio_p95(item["name"], q, "5m"), item["name"], ref=chr(65 + i))
                for i, item in enumerate(istio["workloads"])]
            panels.append(self._panel(
                "timeseries", "Istio service request p95", (0, y, 12, 8), service_targets,
                "p95 request duration by verified Istio destination workload; milliseconds converted to seconds. "
                "A missing workload series is NO DATA, not zero latency.",
                self.PROM, "s", custom=self.TS, options=self.TS_OPTS))
            panels.append(self._panel(
                "timeseries", "Istio service 5xx rate", (12, y, 12, 8),
                [self._prom_t(prom.istio_5xx_pct("5m"), "{{destination_workload}}")],
                "5xx share of requests per destination workload. Zero is emitted only while request traffic exists.",
                self.PROM, "percent", self._th(("red", 0.1)), custom=self.TS, options=self.TS_OPTS,
                extra_defaults={"min": 0, "max": 100}))
            y += 8

        baseline_values = (c.baseline or {}).get("values", {})
        phase_baselines = c.phase_baselines()
        callback_baselines = baseline_values.get("callback_avg_seconds_by_dfsp", {})
        service_baselines = baseline_values.get("istio_p95_seconds_by_service", {})
        candidates = prom.probable_sources(
            "5m", phase_baselines, callback_baselines, service_baselines,
            float(c["latency"]["phase_factor"]), float(c["latency"]["phase_min_seconds"]),
            callback_min, float(c["latency"]["quantile"]))
        if candidates:
            panels.append(self._panel(
                "table", PROBABLE_SOURCE_PANEL, (0, y, 24, 9),
                [self._prom_t(candidates, "slowdown_ratio", instant=True, fmt="table")],
                f"Top 10 phase, DFSP or service slowdowns above {c['latency']['phase_factor']}× their own baseline, "
                "joined with the worst mapped component state. Capture a baseline before using this ranking.",
                self.PROM, options={"showHeader": True, "cellHeight": "sm"}))
        else:
            panels.append(self._panel(
                "text", PROBABLE_SOURCE_PANEL, (0, y, 24, 9), [],
                "A normal-load baseline is required to rank candidate sources.",
                {"type": "grafana", "uid": "-- Grafana --"},
                options={"mode": "markdown", "content":
                         "**No source ranking yet.** Capture a representative baseline with "
                         "`python switchpulse.py --profile sandbox baseline`, then render/deploy again. "
                         "Only sources with a configured, positive baseline are ranked."}))
        y += 9

        return y

    # ============================================================== dashboard
    def dashboard(self):
        c, sql, prom = self.c, self.sql, self.prom
        fr, lat = c["failure_rate"], c["latency"]
        pw = c["participant_watch"]
        W, LW = int(fr["window_minutes"]), int(lat["window_minutes"])
        ledger_enabled = c["ledger_db"]["enabled"]
        t_fail, b_fail = c.failure_threshold(), c.baseline_value("failure_pct")
        q = lat["quantile"]
        TF = "$__timeFilter(tsc.createdDate)"
        P = []
        y = 0

        # ---------------------------------------------------- header + status
        P.append(self._row(f"Status now — last {W} minutes", y)); y += 1
        P.append({"type": "text", "id": self._nid(), "title": "", "transparent": True,
                  "gridPos": {"x": 0, "y": y, "w": 24, "h": 3},
                  "options": {"mode": "markdown", "content": self._header_md(t_fail)}})
        y += 3
        status_panels = []
        if ledger_enabled:
            sql_panels = [
                ("Failure rate", sql.failure_pct_only(TF), "percent", self._th(("red", round(t_fail, 2))),
                 f"Failed / finished transfers in the last {W} minutes (central ledger). Red above {t_fail:.1f}%."),
                ("Completed transfers", self._count_sql("ok"), "short", self._th(base="blue"),
                 "Transfers committed in the window (central ledger)."),
                ("Failed transfers", self._count_sql("fail"), "short", self._th(("red", 1)),
                 "Transfers that ended in a failure state (central ledger)."),
            ]
            status_panels.extend((title, [self._sql_t(query)], desc, self.SQL, unit, threshold)
                                 for title, query, unit, threshold, desc in sql_panels)
        for leg in prom.legs():
            threshold = c.latency_threshold(leg)
            status_panels.append((f"p{int(q * 100)} transfer time — {leg} leg",
                                  [self._prom_t(prom.leg_quantile(leg, q, f"{LW}m"), "p95", instant=True)],
                                  f"Successful {leg}-leg transfer p{int(q * 100)} in the last {LW} minutes. "
                                  f"Red above {threshold:.2f} s.",
                                  self.PROM, "s", self._th(("red", round(threshold, 3)))))
        status_panels.append(("Latency samples (prepare leg)",
                              [self._prom_t(prom.samples(f"{LW}m"), "samples", instant=True)],
                              "Successful prepare-leg observations. NO DATA means the latency feed is blind.",
                              self.PROM, "short", self._th(("green", 1), base="red")))
        x = 0
        width = 24 // len(status_panels)
        for i, (title, targets, desc, ds, unit, th) in enumerate(status_panels):
            w = 24 - x if i == len(status_panels) - 1 else width
            P.append(self._panel("stat", title, (x, y, w, 4), targets, desc, ds, unit, th,
                                 options=self._stat_opts(), timeFrom=f"{W}m", hideTimeOverride=False))
            x += w
        y += 4
        if ledger_enabled:
            P.append(self._panel("stat", BLIND_PANEL, (0, y, 8, 3), [self._sql_t(sql.last_activity())],
                                 "Time of the most recent transfer state change in the central ledger.",
                                 self.SQL, "dateTimeFromNow", self._th(base="text"),
                                 options={**self._stat_opts(), "colorMode": "none"}))
            volume_pos = (8, y, 16, 3)
        else:
            volume_pos = (0, y, 24, 3)
        P.append(self._panel("timeseries", "Transfers processed (prepare leg)", volume_pos,
                             [self._prom_t(prom.requests_rate("1m"), "transfers / s")],
                             "Prepare-leg transfer volume from the verified Mojaloop counter.",
                             self.PROM, "reqps", custom=self.TS, options={**self.TS_OPTS, "legend": {"showLegend": False}}))
        y += 3
        if not ledger_enabled:
            P.append(self._ledger_placeholder_row(y)); y += 1

        # --------------------------------------------------------- incidents
        P.append(self._row("Incidents", y)); y += 1
        P.append({"type": "alertlist", "id": self._nid(), "title": "Active SwitchPulse alerts",
                  "description": "Alerts currently firing or pending for this team.",
                  "gridPos": {"x": 0, "y": y, "w": 12, "h": 8},
                  "options": {"viewMode": "list", "groupMode": "default", "groupBy": [], "maxItems": 20,
                              "sortOrder": 1, "dashboardAlerts": False, "alertName": "",
                              "alertInstanceLabelFilter": f'{{team="{c.team}"}}', "datasource": "grafana",
                              "stateFilter": {"firing": True, "pending": True, "noData": True, "normal": False,
                                              "error": True, "inactive": False},
                              "folder": None, "showInstances": True}})
        P.append({"type": "annolist", "id": self._nid(), "title": "Incident and recovery history",
                  "description": "Alert state changes (firing, pending, resolved) for this dashboard's alerts in the selected time range.",
                  "gridPos": {"x": 12, "y": y, "w": 12, "h": 8},
                  "options": {"onlyFromThisDashboard": True, "onlyInTimeRange": True, "tags": [], "limit": 30,
                              "showUser": False, "showTime": True, "showTags": False, "navigateToPanel": True,
                              "navigateBefore": "10m", "navigateAfter": "10m"}})
        y += 8

        # ---------------------------------------------------------- event 1
        P.append(self._row("Event 1 — Transaction failure rate", y)); y += 1
        if ledger_enabled:
            bars = {**self.TS, "drawStyle": "bars", "fillOpacity": 80, "stacking": {"mode": "normal", "group": "A"}}
            P.append(self._panel("timeseries", "Completed and failed transfers per minute", (0, y, 12, 8),
                                 [self._sql_t(sql.outcomes_per_minute("$__timeGroupAlias(tsc.createdDate, '1m')"), fmt="time_series")],
                                 "Transfers that finished each minute, by outcome (central ledger).",
                                 self.SQL, "short", custom=bars, options=self.TS_OPTS,
                                 overrides=[{"matcher": {"id": "byName", "options": "Failed"},
                                             "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": "red"}}]},
                                            {"matcher": {"id": "byName", "options": "Completed"},
                                             "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": "green"}}]}]))
            P.append(self._panel("timeseries", FAIL_PCT_PANEL, (12, y, 12, 8),
                                 [self._sql_t(sql.failure_pct_per_minute("$__timeGroupAlias(tsc.createdDate, '1m')", b_fail, t_fail),
                                              fmt="time_series")],
                                 f"Failed / finished transfers per minute. The alert uses a {W}-minute window and needs at least "
                                 f"{fr['min_completed_in_window']} finished transfers.",
                                 self.SQL, "percent", custom={**self.TS, "spanNulls": True}, options=self.TS_OPTS,
                                 overrides=[self._dashed("Baseline", "text"), self._dashed("Alert threshold", "red")],
                                 extra_defaults={"min": 0}))
            y += 8
            P.append(self._panel("table", CORRIDOR_PANEL, (0, y, 12, 8),
                                 [self._sql_t(sql.failure_by_corridor(TF))],
                                 "Which payer → payee pairs are failing, in the selected time range.",
                                 self.SQL, options={"showHeader": True, "cellHeight": "sm"},
                                 overrides=[{"matcher": {"id": "byName", "options": "failure_pct"}, "properties": [
                                     {"id": "displayName", "value": "Failure %"}, {"id": "unit", "value": "percent"},
                                     {"id": "decimals", "value": 1},
                                     {"id": "thresholds", "value": self._th(("red", round(t_fail, 2)))},
                                     {"id": "custom.cellOptions", "value": {"type": "color-background"}}]}]))
            P.append(self._panel("table", "Failures by error code", (12, y, 12, 8),
                                 [self._sql_t(sql.failures_by_error(TF))],
                                 "Mojaloop error codes behind the failures. Code 0 = no error record.",
                                 self.SQL, options={"showHeader": True, "cellHeight": "sm"}))
            y += 8
        phases = c["metrics"].get("phases", {})
        if phases:
            P.append(self._panel("timeseries", "Hub processing errors by phase", (0, y, 24, 6),
                                 [self._prom_t(prom.phase_errors_labelled("1m"), "{{phase}}")],
                                 "Errors inside configured hub services (Prometheus, success=\"false\"). "
                                 "Business rejections such as 4001 are not included.",
                                 self.PROM, "short", custom=self.TS, options=self.TS_OPTS))
            y += 6
        if ledger_enabled:
            P.append(self._panel("table", AFFECTED_PANEL, (0, y, 24, 9),
                                 [self._sql_t(sql.affected_transfers(TF, "'^${participant:regex}$'"))],
                                 "Every failed transfer in the time range, with payer, payee, amount and error.",
                                 self.SQL, options={"showHeader": True, "cellHeight": "sm",
                                                    "sortBy": [{"displayName": "time", "desc": True}]}))
            y += 9

        # ---------------------------------------------------------- event 2
        P.append(self._row("Event 2 — Transaction latency", y)); y += 1
        lt, ov = [], []
        ref_index = 0
        for leg in prom.legs():
            threshold = c.latency_threshold(leg)
            for percentile, legend in ((q, f"p{int(q * 100)} {leg}"),
                                       (0.5, f"p50 {leg}")):
                ref = chr(ord("A") + ref_index); ref_index += 1
                lt.append(self._prom_t(prom.leg_quantile(leg, percentile, "2m"), legend, ref))
            threshold_legend = f"Alert threshold {leg}"
            ref = chr(ord("A") + ref_index); ref_index += 1
            lt.append(self._prom_t(prom.with_leg(f"vector({threshold:.4f})", leg), threshold_legend, ref))
            ov.append(self._dashed(threshold_legend, "red"))
            leg_baseline = c.latency_baseline_value(leg)
            if leg_baseline is not None:
                baseline_legend = f"p{int(q * 100)} baseline {leg}"
                ref = chr(ord("A") + ref_index); ref_index += 1
                lt.append(self._prom_t(prom.with_leg(f"vector({leg_baseline:.4f})", leg), baseline_legend, ref))
                ov.append(self._dashed(baseline_legend, "text"))
        P.append(self._panel("timeseries", P95_PANEL, (0, y, 12, 8), lt,
                             "Successful prepare- and fulfil-leg latency. Each leg has its own p95 baseline and alert threshold.",
                             self.PROM, "s", custom=self.TS, options=self.TS_OPTS, overrides=ov, extra_defaults={"min": 0}))
        phase_b = {phase: value for phase, value in c.phase_baselines().items() if phase in phases}
        if phase_b:
            P.append(self._panel("timeseries", PHASE_PANEL, (12, y, 12, 8),
                                 [self._prom_t(prom.phase_slowdown("2m", phase_b, 0), "{{phase}}")],
                                 f"Each phase's average time divided by its own baseline. 1 = normal. The phase that climbs above "
                                 f"{lat['phase_factor']}× is the probable source of a latency increase.",
                                 self.PROM, "x", self._th(("red", float(lat["phase_factor"]))),
                                 custom={**self.TS, "thresholdsStyle": {"mode": "dashed"}}, options=self.TS_OPTS,
                                 extra_defaults={"min": 0}))
        elif phases:
            P.append({"type": "text", "id": self._nid(), "title": PHASE_PANEL,
                      "gridPos": {"x": 12, "y": y, "w": 12, "h": 8},
                      "options": {"mode": "markdown", "content":
                                  "**No baseline captured yet.**\n\nRun normal load, then `python switchpulse.py baseline` "
                                  "and `render`/`deploy` again. This panel will then show how many times slower each phase is "
                                  "than normal, pointing to the probable source of a latency increase."}})
        y += 8
        phases = c["metrics"].get("phases", {})
        if phases:
            P.append(self._panel("timeseries", PHASE_ABS_PANEL, (0, y, 12, 8),
                                 [self._prom_t(prom.phases_labelled("2m"), "{{phase}}")],
                                 "Average seconds per configured phase.",
                                 self.PROM, "s", custom=self.TS, options=self.TS_OPTS))
        dt = [self._prom_t(prom.callback_avg_by_dest(
            "2m", pw["responsiveness"]["callback_min_attempts"]), "{{dest}}")]
        dov = []
        b_cb = c.baseline_value("callback_avg_seconds")
        if b_cb is not None:
            dt.append(self._prom_t(f"vector({b_cb:.4f})", "Baseline (all DFSPs)", "B"))
            dov.append(self._dashed("Baseline (all DFSPs)", "text"))
        P.append(self._panel("timeseries", DFSP_PANEL, (12, y, 12, 8), dt,
                             "Average time each DFSP takes to accept a callback from the hub (label dest). Identifies a slow participant.",
                             self.PROM, "s", custom=self.TS, options=self.TS_OPTS, overrides=dov))
        y += 8
        if ledger_enabled:
            P.append(self._panel("table", "Transfer duration by corridor (ledger, 1-second resolution)", (0, y, 24, 7),
                                 [self._sql_t(sql.durations_by_corridor(TF, lat["slow_transfer_seconds"]))],
                                 f"Cross-check from the central ledger: time from RECEIVED_PREPARE to COMMITTED. The ledger stores whole seconds, "
                                 f"so use it for multi-second delays only. 'slow_transfers' = transfers of {lat['slow_transfer_seconds']} s or more.",
                                 self.SQL, options={"showHeader": True, "cellHeight": "sm"},
                                 overrides=[{"matcher": {"id": "byName", "options": "avg_seconds"},
                                             "properties": [{"id": "unit", "value": "s"}, {"id": "decimals", "value": 1}]},
                                            {"matcher": {"id": "byName", "options": "max_seconds"},
                                             "properties": [{"id": "unit", "value": "s"}]}]))
            y += 7

        # ------------------------------------------------ Challenge 2
        P.append(self._row("Challenge 2: Participant watch", y)); y += 1
        if ledger_enabled:
            if pw["source"] == "ledger_db":
                liquidity_targets = [self._sql_t(sql.participant_liquidity(
                    participants=pw["participants"], currencies=pw["currencies"]))]
                liquidity_ds = self.SQL
                liquidity_desc = ("Ledger position and reserved amount versus NDC and settlement liquidity cover. "
                                  "NO DATA means a required account or limit is missing.")
            else:
                liquidity_targets = [self._prom_t(metric, legend, ref=chr(65 + i), instant=True)
                                     for i, (legend, metric) in enumerate(prom.participant_metrics())]
                liquidity_ds = self.PROM
                liquidity_desc = ("Live central-ledger admin API metrics from hub-exporter. "
                                  "NO DATA means the exporter or its Prometheus scrape is unavailable.")
            P.append(self._panel("table", LIQUIDITY_PANEL, (0, y, 24, 9),
                                 liquidity_targets, liquidity_desc,
                                 liquidity_ds, options={"showHeader": True, "cellHeight": "sm"},
                                 overrides=[{"matcher": {"id": "byName", "options": "utilisation_pct"},
                                             "properties": [{"id": "unit", "value": "percent"},
                                                            {"id": "thresholds", "value": self._th(
                                                                ("orange", float(pw["warning_pct"])),
                                                                ("red", float(pw["critical_pct"])))},
                                                            {"id": "custom.cellOptions", "value": {"type": "color-background"}}]}]))
            y += 9
        if ledger_enabled and pw["source"] == "admin_api":
            history = self._panel("timeseries", LIQUIDITY_HISTORY_PANEL, (0, y, 24, 8),
                                  [self._prom_t("hub_participant_utilisation_pct", "{{participant}} / {{currency}}")],
                                  "Participant utilisation from the admin API exporter. Warning and critical lines are absolute limits.",
                                  self.PROM, "percent", custom={**self.TS, "thresholdsStyle": {"mode": "dashed"}},
                                  options=self.TS_OPTS,
                                  extra_defaults={"min": 0, "thresholds": self._th(
                                      ("orange", float(pw["warning_pct"])),
                                      ("red", float(pw["critical_pct"])))},
                                  overrides=[self._dashed("Warning", "orange"), self._dashed("Critical", "red")])
        elif ledger_enabled:
            history = {"type": "text", "id": self._nid(), "title": LIQUIDITY_HISTORY_PANEL,
                       "description": "Historical position snapshots are not available from the current-state ledger source.",
                       "gridPos": {"x": 0, "y": y, "w": 24, "h": 8},
                       "options": {"mode": "markdown",
                                   "content": "**Utilisation history and time-to-limit forecast require `participant_watch.source: admin_api` and the exporter scrape target.**\n\nThe ledger source provides a current snapshot only; this view does not fabricate a trend."}}
            self.panel_ids[LIQUIDITY_HISTORY_PANEL] = history["id"]
        if ledger_enabled:
            P.append(history)
            y += 8
        failure_title = "Callback failure rate by DFSP"
        P.append(self._panel("timeseries", failure_title, (0, y, 12, 7),
                             [self._prom_t(prom.callback_failure_pct(
                                 f"{pw['responsiveness']['window_minutes']}m",
                                 pw["responsiveness"]["callback_min_attempts"]), "{{dest}}")],
                             f"Callback failure percentage by destination, shown only at or above "
                             f"{pw['responsiveness']['callback_min_attempts']} attempts.",
                             self.PROM, "percent",
                             self._th(("orange", 0.001),
                                      ("red", float(pw["responsiveness"]["callback_failure_pct"]))),
                             custom=self.TS, options=self.TS_OPTS, extra_defaults={"min": 0, "max": 100}))
        P.append(self._panel("table", PARTICIPANT_STATUS_PANEL, (12, y, 12, 7),
                             [self._prom_t(prom.callback_status(
                                 f"{pw['responsiveness']['window_minutes']}m",
                                 pw["responsiveness"]["callback_failure_pct"]),
                                 "{{dest}} — {{status}}", instant=True, fmt="table")],
                             "Responding means attempts exist and failures are below threshold. NO TRAFFIC means the destination has no attempts.",
                             self.PROM, options={"showHeader": True, "cellHeight": "sm"}))
        y += 7
        if ledger_enabled:
            P.append(self._panel("table", STUCK_PANEL, (0, y, 24, 6),
                             [self._sql_t(sql.participant_stuck(Sql.window(pw["responsiveness"]["window_minutes"]),
                                                                pw["responsiveness"]["stuck_reserved_seconds"]))],
                             "Latest ledger state is RESERVED longer than the configured age.",
                             self.SQL, options={"showHeader": True, "cellHeight": "sm"}))
            y += 6
            P.append(self._panel("table", PARTICIPANT_AFFECTED_PANEL, (0, y, 24, 8),
                             [self._sql_t(sql.participant_affected_transfers(
                                 TF, "^${participant:regex}$", 100))],
                             "Stuck, expired and aborted transfers for the selected participant.",
                             self.SQL, options={"showHeader": True, "cellHeight": "sm"}))
            y += 8

        y = self._service_impact_row(P, y)

        participants = []
        if ledger_enabled:
            participants = [{
                "type": "query", "name": "participant", "label": "Participant", "datasource": self.SQL,
                "query": Sql.participants(), "definition": Sql.participants(),
                "multi": True, "includeAll": True, "allValue": ".*", "refresh": 1, "sort": 1,
                "current": {"selected": True, "text": ["All"], "value": ["$__all"]}, "options": [], "hide": 0}]
        return {
            "uid": c.dashboard_uid,
            "title": f"SwitchPulse — Hub operations ({c.team})",
            "description": "Mojaloop hub monitoring: per-leg latency, transaction failure rate when central_ledger is configured, participant responsiveness, and configured service-to-flow health.",
            "tags": ["switchpulse", "mojaloop", "track-3", c.team],
            "timezone": "browser", "schemaVersion": 39, "version": 1, "editable": True,
            "graphTooltip": 1, "refresh": "10s", "liveNow": False,
            "time": {"from": "now-1h", "to": "now"},
            "timepicker": {"refresh_intervals": ["10s", "30s", "1m", "5m"]},
            "templating": {"list": participants},
            "annotations": {"list": [{"builtIn": 1, "datasource": {"type": "grafana", "uid": "-- Grafana --"},
                                      "enable": True, "hide": True, "iconColor": "rgba(0, 211, 255, 1)",
                                      "name": "Annotations & Alerts", "type": "dashboard"}]},
            "links": [], "panels": P,
        }

    def _count_sql(self, which):
        states = self.sql.ok if which == "ok" else self.sql.fail
        name = "completed" if which == "ok" else "failed"
        ins = ", ".join(f"'{s}'" for s in states)
        return f"""SELECT
  COUNT(DISTINCT tsc.transferId) AS {name}
FROM transferStateChange tsc
WHERE $__timeFilter(tsc.createdDate)
  AND tsc.transferStateId IN ({ins})"""

    def _header_md(self, t_fail):
        c = self.c
        b = c.baseline
        if b:
            v = b.get("values", {})
            w = b.get("window", {})
            p95_by_leg = v.get("p95_seconds_by_leg") or {}
            leg_values = ", ".join(
                f"{leg} p95 {self._fmt(p95_by_leg.get(leg), ' s')}" for leg in self.prom.legs())
            base = (f"**Baseline** measured {w.get('start_utc', '?')} → {w.get('end_utc', '?')} UTC: "
                    f"{leg_values or 'no per-leg latency baseline'}; failure {self._fmt(v.get('failure_pct'), '%')}.")
        else:
            base = ("**Baseline not captured yet.** Thresholds below are the configured minimums. "
                    "Run normal load, then `python switchpulse.py baseline`.")
        legs = ", ".join(f"{leg} p95 > **{c.latency_threshold(leg):.2f} s**" for leg in self.prom.legs())
        failure_text = (f"failure rate > **{t_fail:.1f}%**" if c["ledger_db"]["enabled"]
                        else "failure-rate monitoring requires central_ledger MySQL")
        return (f"{base} &nbsp; **Alert when** {failure_text} over {c['failure_rate']['window_minutes']} min"
                f"{', or ' + legs if legs else ''} over {c['latency']['window_minutes']} min. "
                f"&nbsp; NO DATA means the feed is missing — not that the hub is healthy.")

    @staticmethod
    def _fmt(v, unit):
        return "n/a" if v is None else f"{float(v):.3g}{unit}"

    # ============================================================ alert rules
    def _rule(self, uid, title, ds, model, op, value, pending, severity, event, summary, description,
              panel_title, no_data="OK", window_s=600, extra_labels=None,
              runbook_url=None, extra_queries=None):
        c = self.c
        ann = {"summary": summary, "description": description}
        if runbook_url:
            ann["runbook_url"] = runbook_url
        if panel_title in self.panel_ids:
            ann["__dashboardUid__"] = c.dashboard_uid
            ann["__panelId__"] = str(self.panel_ids[panel_title])
        rule = {
            "uid": uid[:40], "title": title, "ruleGroup": c.rule_group, "folderUID": c.folder_uid,
            "orgID": 1, "condition": "C",
            "data": [
                {"refId": "A", "relativeTimeRange": {"from": window_s, "to": 0},
                 "datasourceUid": ds["uid"], "model": dict(model, refId="A", datasource=ds,
                                                         intervalMs=1000, maxDataPoints=43200)},
                {"refId": "B", "relativeTimeRange": {"from": 0, "to": 0}, "datasourceUid": "__expr__",
                 "model": {"refId": "B", "type": "reduce", "expression": "A", "reducer": "last",
                           "settings": {"mode": "dropNN"},
                           "datasource": {"type": "__expr__", "uid": "__expr__"}}},
                {"refId": "C", "relativeTimeRange": {"from": 0, "to": 0}, "datasourceUid": "__expr__",
                 "model": {"refId": "C", "type": "threshold", "expression": "B",
                           "conditions": [{"evaluator": {"type": op, "params": [value]}}],
                           "datasource": {"type": "__expr__", "uid": "__expr__"}}}],
            "noDataState": no_data, "execErrState": "Error", "for": pending, "isPaused": False,
            "labels": dict({"team": c.team, "source": "switchpulse", "event": event, "severity": severity},
                           **(extra_labels or {})),
            "annotations": ann,
        }
        for item in extra_queries or []:
            ref, reduce_ref = item["ref"], item["reduce_ref"]
            query_ds = item.get("datasource", ds)
            query_model = dict(item["model"], refId=ref, datasource=query_ds,
                               intervalMs=1000, maxDataPoints=43200)
            rule["data"].append({
                "refId": ref, "relativeTimeRange": {"from": window_s, "to": 0},
                "datasourceUid": query_ds["uid"], "model": query_model})
            rule["data"].append({
                "refId": reduce_ref, "relativeTimeRange": {"from": 0, "to": 0},
                "datasourceUid": "__expr__",
                "model": {"refId": reduce_ref, "type": "reduce", "expression": ref, "reducer": "last",
                          "settings": {"mode": "dropNN"},
                          "datasource": {"type": "__expr__", "uid": "__expr__"}}})
        mode = c["grafana"].get("contact_point", {}).get("mode", "create")
        if mode != "default-policy":
            rule["notification_settings"] = {"receiver": c["grafana"]["contact_point"]["name"]}
        return rule

    def _link(self, extra=""):
        base = f"{self.url}/d/{self.c.dashboard_uid}" if self.url else f"/d/{self.c.dashboard_uid}"
        return base + extra

    def _runbook_url(self, anchor):
        return f"{self.c['service_impact']['runbook_base_url'].rstrip('/')}#{anchor}"

    @staticmethod
    def _rule_value_queries(prom, impact):
        return [
            {"ref": "D", "reduce_ref": "E", "model": {"expr": prom.component_availability(),
             "instant": True, "range": False, "editorMode": "code"}},
            {"ref": "F", "reduce_ref": "G", "model": {"expr": prom.component_spec(),
             "instant": True, "range": False, "editorMode": "code"}},
            {"ref": "H", "reduce_ref": "I", "model": {"expr": prom.component_restarts(
                impact["restart_window"]), "instant": True, "range": False, "editorMode": "code"}},
        ]

    def rules(self):
        if not self.panel_ids:
            self.dashboard()   # panel ids are needed for alert -> panel links
        c, sql, prom = self.c, self.sql, self.prom
        fr, lat, bl = c["failure_rate"], c["latency"], c["blind"]
        pw = c["participant_watch"]
        W, LW = int(fr["window_minutes"]), int(lat["window_minutes"])
        ledger_enabled = c["ledger_db"]["enabled"]
        t_fail = c.failure_threshold()
        b_fail = c.baseline_value("failure_pct")
        base_txt = lambda v, u: "no baseline" if v is None else f"baseline {v:.3g}{u}"
        pre = f"sp-{c.team}"
        q = lat["quantile"]
        R = []
        sqlm = lambda s, fmt="table": {"rawSql": s, "format": fmt, "rawQuery": True, "editorMode": "code"}
        promm = lambda e: {"expr": e, "instant": True, "range": False, "editorMode": "code"}

        if ledger_enabled:
            R.append(self._rule(
                f"{pre}-fail-hub", "SwitchPulse: transfer failure rate above threshold", self.SQL,
                sqlm(sql.failure_pct_only(Sql.window(W), fr["min_completed_in_window"])),
                "gt", round(t_fail, 3), fr["pending_for"], "critical", "failure_rate",
                f"{{{{ printf \"%.1f\" $values.B.Value }}}}% of transfers failed in the last {W} min "
                f"(threshold {t_fail:.1f}%, {base_txt(b_fail, '%')})",
                "Hub-wide failure rate is above normal. Affected corridors and transfer IDs: "
                + self._link(f"?from=now-30m&to=now&viewPanel={self.panel_ids.get(AFFECTED_PANEL, '')}"),
                FAIL_PCT_PANEL))
            R.append(self._rule(
                f"{pre}-fail-corridor", "SwitchPulse: failing payment corridor", self.SQL,
                sqlm(sql.failure_by_corridor(Sql.window(W), fr["corridor_min_completed"], pct_only=True)),
                "gt", round(t_fail, 3), fr["pending_for"], "critical", "failure_rate",
                f"Transfers {{{{ $labels.payer }}}} → {{{{ $labels.payee }}}} are failing at "
                f"{{{{ printf \"%.1f\" $values.B.Value }}}}% (last {W} min, threshold {t_fail:.1f}%)",
                "Affected participants: payer {{ $labels.payer }}, payee {{ $labels.payee }}. Failed transfer IDs and error codes: "
                + self._link("?from=now-30m&to=now&var-participant={{ $labels.payee }}"),
                CORRIDOR_PANEL))
        for leg in prom.legs():
            leg_threshold = c.latency_threshold(leg)
            leg_baseline = c.latency_baseline_value(leg)
            R.append(self._rule(
                f"{pre}-lat-{leg}-p95", f"SwitchPulse: {leg} leg latency above threshold", self.PROM,
                promm(prom.leg_quantile(leg, q, f"{LW}m")), "gt", round(leg_threshold, 4),
                lat["pending_for"], "warning", "latency",
                f"p{int(q * 100)} {leg} leg time is {{{{ printf \"%.2f\" $values.B.Value }}}} s over the last {LW} min "
                f"(threshold {leg_threshold:.2f} s, {base_txt(leg_baseline, ' s')})",
                f"The {leg} leg is slower than its measured baseline. See the per-leg latency panel: "
                + self._link("?from=now-30m&to=now"), P95_PANEL,
                window_s=LW * 60, extra_labels={"leg": leg}))
        phase_b = {phase: value for phase, value in c.phase_baselines().items() if phase in prom.m.get("phases", {})}
        if phase_b:
            R.append(self._rule(
                f"{pre}-lat-phase", "SwitchPulse: payment phase slower than baseline", self.PROM,
                promm(prom.phase_slowdown(f"{LW}m", phase_b, lat["phase_min_seconds"])),
                "gt", float(lat["phase_factor"]), lat["pending_for"], "warning", "latency",
                f"Phase {{{{ $labels.phase }}}} is {{{{ printf \"%.1f\" $values.B.Value }}}}× slower than its baseline "
                f"(alert above {lat['phase_factor']}×)",
                "Probable source of the latency increase: the {{ $labels.phase }} phase. "
                + self._link("?from=now-30m&to=now"), PHASE_PANEL))
        b_cb = c.baseline_value("callback_avg_seconds")
        if b_cb:
            R.append(self._rule(
                f"{pre}-lat-dfsp", "SwitchPulse: slow participant (DFSP)", self.PROM,
                promm(prom.callback_slowdown(
                    f"{LW}m", b_cb, lat["phase_min_seconds"],
                    pw["responsiveness"]["callback_min_attempts"])),
                "gt", float(lat["phase_factor"]), lat["pending_for"], "warning", "latency",
                f"DFSP {{{{ $labels.dest }}}} takes {{{{ printf \"%.1f\" $values.B.Value }}}}× its normal time "
                f"to accept hub callbacks (alert above {lat['phase_factor']}×)",
                "Affected participant: {{ $labels.dest }}. Transfers to and from it are delayed. "
                + self._link("?from=now-30m&to=now&var-participant={{ $labels.dest }}"), DFSP_PANEL))
        if ledger_enabled:
            R.append(self._rule(
                f"{pre}-blind-ledger", "SwitchPulse: no transfers recorded (monitoring blind)", self.SQL,
                sqlm(sql.finished_count(Sql.window(bl["no_transfers_minutes"]))),
                "lt", 1, bl["pending_for"], "warning", "monitoring",
                f"No transfer finished in the central ledger in the last {bl['no_transfers_minutes']} min",
                "Either there is no traffic, or SwitchPulse cannot read the central ledger. Failure-rate monitoring is blind until this clears.",
                BLIND_PANEL, no_data="Alerting"))
        R.append(self._rule(
            f"{pre}-blind-metrics", "SwitchPulse: no latency measurements (monitoring blind)", self.PROM,
            promm(prom.samples(f"{bl['no_transfers_minutes']}m", "prepare")),
            "lt", 1, bl["pending_for"], "warning", "monitoring",
            f"No successful prepare-leg timing received from Prometheus in the last {bl['no_transfers_minutes']} min",
            "Either there is no traffic, or the prepare-leg metric is not scraped (run `switchpulse.py check`). "
            "Latency monitoring is blind until this clears.",
            P95_PANEL, no_data="Alerting"))

        impact = c["service_impact"]
        if impact["enabled"]:
            component_labels = {
                "component": "{{ $labels.component }}",
                "namespace": "{{ $labels.namespace }}",
                "flow": "{{ $labels.flow }}",
                "runbook": "{{ $labels.runbook }}",
            }
            component_values = self._rule_value_queries(prom, impact)
            down_query = promm(prom.component_state(impact["restart_window"], "DOWN"))
            down_query["instant"] = True
            R.append(self._rule(
                f"{pre}-component-down", "SwitchPulse: component down", self.PROM, down_query,
                "gt", 3.5, impact["down_pending_for"],
                "critical", "component_down",
                "{{ $labels.component }} in {{ $labels.namespace }} is DOWN; impacted flow "
                "{{ $labels.flow }} ({{ $labels.severity }}).",
                f"Available replicas: {{{{ printf \"%.0f\" $values.E.Value }}}} of "
                f"{{{{ printf \"%.0f\" $values.G.Value }}}}; restart increase in "
                f"{impact['restart_window']}: {{{{ printf \"%.0f\" $values.I.Value }}}}. "
                "Check the service-to-flow map for relationship confidence and inspect the runbook.",
                COMPONENT_HEALTH_PANEL, window_s=600, extra_labels=component_labels,
                runbook_url=self._runbook_url("{{ $labels.runbook }}"),
                extra_queries=component_values))

            degraded_expr = (
                f'({prom.component_state(impact["restart_window"], "DEGRADED")}) or '
                f'({prom.component_state(impact["restart_window"], "RESTARTING")})')
            R.append(self._rule(
                f"{pre}-component-degraded", "SwitchPulse: component degraded or restarting", self.PROM,
                promm(degraded_expr), "gt", 1, impact["degraded_pending_for"],
                "warning", "component_degraded",
                "{{ $labels.component }} in {{ $labels.namespace }} is {{ $labels.status }}; "
                "impacted flow {{ $labels.flow }}.",
                f"Available replicas: {{{{ printf \"%.0f\" $values.E.Value }}}} of "
                f"{{{{ printf \"%.0f\" $values.G.Value }}}}; restart increase in "
                f"{impact['restart_window']}: {{{{ printf \"%.0f\" $values.I.Value }}}}. "
                "Check the service-to-flow map for relationship confidence.",
                COMPONENT_HEALTH_PANEL, extra_labels=component_labels,
                runbook_url=self._runbook_url("{{ $labels.runbook }}"),
                extra_queries=component_values))

            impaired = prom.component_state(impact["restart_window"], "DOWN")
            R.append(self._rule(
                f"{pre}-flow-impaired", "SwitchPulse: flow impaired by component failure", self.PROM,
                promm(impaired), "gt", 3.5, impact["down_pending_for"],
                "critical", "flow_impaired",
                "{{ $labels.flow }} flow is impaired by {{ $labels.component }} in {{ $labels.namespace }}.",
                "Failed component: {{ $labels.component }}. Flow: {{ $labels.flow }}. "
                "Check the service-to-flow map for relationship confidence.",
                COMPONENT_HEALTH_PANEL, extra_labels=component_labels,
                runbook_url=self._runbook_url("{{ $labels.runbook }}")))

            blind_expr = prom.component_state(
                impact["blind_pending_for"], "NO DATA", include_flows=False)
            R.append(self._rule(
                f"{pre}-blind-service-health", "SwitchPulse: service health feed blind", self.PROM,
                promm(blind_expr), "gt", 4, impact["blind_pending_for"],
                "warning", "service_health_blind",
                "No kube-state-metrics data for {{ $labels.component }} in {{ $labels.namespace }}.",
                "The component health feed is missing; this is a monitoring/data-source problem, not a healthy state. "
                "Check kube-state-metrics and the Prometheus scrape.",
                COMPONENT_HEALTH_PANEL, no_data="Alerting",
                extra_labels={"component": component_labels["component"],
                              "namespace": component_labels["namespace"],
                              "runbook": component_labels["runbook"]},
                runbook_url=self._runbook_url("{{ $labels.runbook }}")))

            baseline_values = (c.baseline or {}).get("values", {})
            source_expr = prom.probable_sources(
                f"{LW}m", c.phase_baselines(), baseline_values.get("callback_avg_seconds_by_dfsp", {}),
                baseline_values.get("istio_p95_seconds_by_service", {}),
                float(lat["phase_factor"]), float(lat["phase_min_seconds"]),
                pw["responsiveness"]["callback_min_attempts"], float(q))
            if source_expr:
                latency_firing = " or ".join(
                    f"({prom.leg_quantile(leg, q, f'{LW}m')} > {c.latency_threshold(leg):.6f})"
                    for leg in prom.legs())
                source_alert = (f"({source_expr}) and on() "
                                f"(max({latency_firing}) > 0)")
                R.append(self._rule(
                    f"{pre}-lat-probable-source", "SwitchPulse: probable latency source", self.PROM,
                    promm(source_alert), "gt", float(lat["phase_factor"]), lat["pending_for"],
                    "warning", "latency_source",
                    "{{ $labels.source_type }} {{ $labels.source }} is the probable latency source "
                    "({{ $labels.status }} component state).",
                    "The slowdown ratio is above its source baseline while a prepare/fulfil latency threshold is firing. "
                    "Component mapping is configuration-driven and may be assumed; check the linked runbook.",
                    PROBABLE_SOURCE_PANEL,
                    extra_labels={"source": "{{ $labels.source }}",
                                  "source_type": "{{ $labels.source_type }}",
                                  "component": "{{ $labels.component }}",
                                  "component_state": "{{ $labels.status }}",
                                  "flow": "{{ $labels.flow }}",
                                  "runbook": "{{ $labels.runbook }}"},
                    runbook_url=self._runbook_url("{{ $labels.runbook }}")))

        pw_pending = pw["pending_for"]
        if ledger_enabled and pw["source"] == "ledger_db":
            liquidity = sqlm(sql.participant_liquidity_alert(
                pw["warning_pct"], pw["min_headroom_amount"], pw["participants"], pw["currencies"]), "time_series")
            liquidity_ds = self.SQL
            critical_liquidity = sqlm(sql.participant_liquidity_alert(
                pw["critical_pct"], None, pw["participants"], pw["currencies"]), "time_series")
        elif pw["source"] == "admin_api":
            liquidity = promm(prom.participant_utilisation_alert(pw["warning_pct"]))
            liquidity_ds = self.PROM
            critical_liquidity = promm(prom.participant_utilisation_alert(pw["critical_pct"]))
        else:
            liquidity = critical_liquidity = liquidity_ds = None
        if liquidity is not None:
            R.append(self._rule(
                f"{pre}-pw-liquidity-warning", "SwitchPulse: participant liquidity warning", liquidity_ds,
                liquidity, "gt", float(pw["warning_pct"]),
                pw_pending["liquidity_warning"], "warning", "participant_liquidity",
                "Participant {{ $labels.participant }} / {{ $labels.currency }} is approaching its liquidity limit",
                "Binding limit {{ $labels.binding_limit }}. Headroom and affected transfers: "
                + self._link(f"?from=now-30m&to=now&var-participant={{{{ $labels.participant }}}}&viewPanel={self.panel_ids.get(LIQUIDITY_PANEL, '')}"),
                LIQUIDITY_PANEL, no_data="OK",
                extra_labels={"participant": "{{ $labels.participant }}", "currency": "{{ $labels.currency }}"}))
        if pw["source"] == "admin_api" and pw["min_headroom_amount"] is not None:
            R.append(self._rule(
                f"{pre}-pw-headroom", "SwitchPulse: participant headroom below floor", self.PROM,
                promm(f"hub_participant_headroom < {float(pw['min_headroom_amount'])}"),
                "lt", float(pw["min_headroom_amount"]), pw_pending["liquidity_warning"],
                "warning", "participant_liquidity",
                "Participant {{ $labels.participant }} / {{ $labels.currency }} is below minimum liquidity headroom",
                "The binding limit is {{ $labels.limit }}. Review participant position and reserved transfers.",
                LIQUIDITY_PANEL,
                extra_labels={"participant": "{{ $labels.participant }}",
                              "currency": "{{ $labels.currency }}"}))
        if critical_liquidity is not None:
            R.append(self._rule(
                f"{pre}-pw-liquidity-critical", "SwitchPulse: participant liquidity critical", liquidity_ds,
                critical_liquidity, "gt", float(pw["critical_pct"]),
                pw_pending["liquidity_critical"], "critical", "participant_liquidity",
                "Participant {{ $labels.participant }} / {{ $labels.currency }} has critical liquidity utilisation",
                "Binding limit {{ $labels.binding_limit }}; stop or reverse load and inspect affected transfers.",
                LIQUIDITY_PANEL, no_data="OK",
                extra_labels={"participant": "{{ $labels.participant }}", "currency": "{{ $labels.currency }}"}))
        if pw["source"] == "admin_api":
            R.append(self._rule(
                f"{pre}-pw-ttl", "SwitchPulse: participant time to limit", self.PROM,
                promm("hub_participant_minutes_to_limit"), "lt", float(pw["time_to_limit_warning_minutes"]),
                pw_pending["time_to_limit"], "warning", "participant_time_to_limit",
                "Participant {{ $labels.participant }} is forecast to reach its limit in "
                "{{ printf \"%.1f\" $values.B.Value }} minutes",
                "Forecast source: configured rising position trend.",
                LIQUIDITY_HISTORY_PANEL,
                extra_labels={"participant": "{{ $labels.participant }}",
                              "currency": "{{ $labels.currency }}"}))
        R.append(self._rule(
            f"{pre}-pw-callback-down", "SwitchPulse: participant callback failures", self.PROM,
            promm(prom.callback_failure_pct(
                f"{pw['responsiveness']['window_minutes']}m",
                pw["responsiveness"]["callback_min_attempts"])),
            "gt", float(pw["responsiveness"]["callback_failure_pct"]),
            pw_pending["participant_down"], "critical", "participant_not_responding",
            "DFSP {{ $labels.dest }} callback failures are at "
            "{{ printf \"%.1f\" $values.B.Value }}%",
            "The affected participant is {{ $labels.dest }}. See the participant's transfers: "
            + self._link(f"?from=now-30m&to=now&var-participant={{{{ $labels.dest }}}}&viewPanel={self.panel_ids.get(PARTICIPANT_AFFECTED_PANEL, '')}"),
            PARTICIPANT_STATUS_PANEL,
            extra_labels={"participant": "{{ $labels.dest }}"}))
        if ledger_enabled:
            R.append(self._rule(
                f"{pre}-pw-stuck-down", "SwitchPulse: participant stuck transfers", self.SQL,
                sqlm(sql.participant_stuck_alert(pw["responsiveness"]["stuck_reserved_seconds"]), "time_series"),
                "gt", float(pw["responsiveness"]["stuck_min_transfers"]) - 0.0001,
                pw_pending["participant_down"], "critical", "participant_not_responding",
                "Payee {{ $labels.participant }} has stuck reserved transfers",
                "Affected DFSP: {{ $labels.participant }}. Stuck and expired transfer IDs: "
                + self._link(f"?from=now-30m&to=now&var-participant={{{{ $labels.participant }}}}&viewPanel={self.panel_ids.get(PARTICIPANT_AFFECTED_PANEL, '')}"),
                STUCK_PANEL,
                extra_labels={"participant": "{{ $labels.participant }}"}))
        if ledger_enabled and pw["source"] == "ledger_db":
            blind_ds = self.SQL
            blind_model = sqlm("SELECT COUNT(*) AS participant_rows FROM (" +
                               sql.participant_liquidity(participants=pw["participants"],
                                                         currencies=pw["currencies"]) + ") pw")
            blind_op, blind_value = "lt", 1
        elif pw["source"] == "admin_api":
            blind_ds = self.PROM
            blind_model = promm(prom.participant_watch_blind())
            blind_op, blind_value = "gt", 0
        else:
            blind_ds = None
        if blind_ds is not None:
            R.append(self._rule(
                f"{pre}-pw-blind", "SwitchPulse: participant watch feed blind", blind_ds,
                blind_model, blind_op, blind_value, pw_pending["blind"], "warning", "participant_watch",
                "No participant liquidity data is being received",
                "The ledger participant/limit feed or admin API exporter/scrape is unavailable; NO DATA is a monitoring problem.",
                LIQUIDITY_PANEL, no_data="Alerting"))
        return R

    # =========================================================== contact point
    def contact_point(self):
        cp = self.c["grafana"]["contact_point"]
        kind = cp["type"]
        env = {"webhook": ("url", "ALERT_WEBHOOK_URL"), "email": ("addresses", "ALERT_EMAIL_ADDRESSES"),
               "slack": ("url", "ALERT_SLACK_URL")}
        if kind not in env:
            raise ValueError(f"contact_point.type must be one of {', '.join(env)}")
        key, var = env[kind]
        settings = {key: f"${{{var}}}"}
        if kind == "webhook":
            settings["httpMethod"] = "POST"
        return {"uid": f"{self.c.team}-sp-cp"[:40], "name": cp["name"], "type": kind,
                "settings": settings, "disableResolveMessage": False}

    def write_all(self, out_dir):
        os.makedirs(out_dir, exist_ok=True)
        files = {"dashboard.json": self.dashboard(), "alert-rules.json": self.rules()}
        if self.c["grafana"].get("contact_point", {}).get("mode", "create") == "create":
            files["contact-point.json"] = self.contact_point()
        for name, obj in files.items():
            with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
                json.dump(obj, f, indent=2, ensure_ascii=False)
        return [os.path.join(out_dir, n) for n in files]
