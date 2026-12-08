"""Dashboard and alert-rule generation: structure, query syntax, thresholds."""
import copy
import json
import os
import re

import promql_parser
import pytest
import sqlglot
import yaml

from pulse.config import Config, ConfigError
from pulse.queries import Prom
from pulse.render import Renderer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

BASELINE = {"window": {"start_utc": "2026-12-07 10:00:00", "end_utc": "2026-12-07 10:20:00", "minutes": 20},
            "values": {"finished_transfers": 1200, "failure_pct": 1.0,
                       "p95_seconds_by_leg": {"prepare": 0.4, "fulfil": 0.3},
                       "callback_avg_seconds": 0.05,
                       "phase_avg_seconds": {"discovery": 0.03, "transfer_prepare": 0.08,
                                             "transfer_fulfil": 0.06}}}


def make_cfg(tmp_path, baseline=None, **over):
    data = yaml.safe_load(open(os.path.join(ROOT, "config", "switchpulse.yaml")))
    data["grafana"]["prometheus_uid"], data["grafana"]["mysql_uid"] = "prom1", "my1"
    data["baseline"]["file"] = str(tmp_path / "baseline.yaml")
    for k, v in over.items():
        data[k] = v
    if baseline:
        yaml.safe_dump(baseline, open(tmp_path / "baseline.yaml", "w"))
    return Config(data, ROOT)


def all_targets(dash):
    for p in dash["panels"]:
        for t in p.get("targets", []):
            yield p, t


def check_queries(dash, rules):
    n = 0
    for p, t in all_targets(dash):
        if "expr" in t:
            if (t.get("datasource") or {}).get("type") == "loki":
                assert t.get("queryType") == "range"
                assert t["expr"].startswith("{namespace=")
            else:
                promql_parser.parse(t["expr"])
        else:
            sql = t["rawSql"].replace("${participant:regex}", "x")
            sql = re.sub(r"\$__timeGroupAlias\(([^,]+),[^)]*\)", r"\1 AS time", sql)
            sql = re.sub(r"\$__timeFilter\(([^)]+)\)", r"\1 > '2026-01-01'", sql)
            assert "$" not in sql.replace("$'", ""), f"unresolved macro in {p['title']}"
            sqlglot.parse_one(sql, read="mysql")
        n += 1
    for r in rules:
        m = r["data"][0]["model"]
        promql_parser.parse(m["expr"]) if "expr" in m else sqlglot.parse_one(m["rawSql"], read="mysql")
        n += 1
    return n


@pytest.mark.parametrize("with_baseline", [False, True])
def test_dashboard_and_rules_are_valid(tmp_path, with_baseline):
    cfg = make_cfg(tmp_path, BASELINE if with_baseline else None)
    r = Renderer(cfg, "https://grafana.example")
    dash, rules = r.dashboard(), r.rules()
    assert check_queries(dash, rules) > 20
    ids = [p["id"] for p in dash["panels"]]
    assert len(ids) == len(set(ids))
    cells = set()
    for p in dash["panels"]:
        g = p["gridPos"]
        assert g["x"] + g["w"] <= 24
        for x in range(g["x"], g["x"] + g["w"]):
            for y in range(g["y"], g["y"] + g["h"]):
                assert (x, y) not in cells, f"overlap at {p['title']}"
                cells.add((x, y))
    panel_ids = {str(p["id"]) for p in dash["panels"]}
    for rule in rules:
        assert rule["annotations"]["__panelId__"] in panel_ids
        assert rule["annotations"]["__dashboardUid__"] == dash["uid"]
        assert rule["labels"]["team"] == cfg.team
        assert rule["notification_settings"]["receiver"] == "switchpulse-support"
        assert len(rule["uid"]) <= 40
    assert len({x["uid"] for x in rules}) == len(rules)
    titles = {x["title"] for x in rules}
    if with_baseline:
        assert {"SwitchPulse: payment phase slower than baseline", "SwitchPulse: slow participant (DFSP)"} <= titles
    else:
        assert "SwitchPulse: payment phase slower than baseline" not in titles   # needs a baseline
    assert "SwitchPulse: participant callback failures" in titles
    assert "SwitchPulse: participant stuck transfers" in titles


def test_thresholds_follow_baseline(tmp_path):
    cfg = make_cfg(tmp_path)
    assert cfg.failure_threshold() == 5.0 and cfg.latency_threshold() == 0.5      # configured minimums
    cfg = make_cfg(tmp_path, BASELINE)
    assert cfg.failure_threshold() == 6.0        # baseline 1 % + margin 5
    assert cfg.latency_threshold("prepare") == 0.8
    assert cfg.latency_threshold("fulfil") == 0.6
    rules = {r["title"]: r for r in Renderer(cfg).rules()}
    th = lambda t: rules[t]["data"][2]["model"]["conditions"][0]["evaluator"]["params"][0]  # noqa: E731
    assert th("SwitchPulse: transfer failure rate above threshold") == 6.0
    assert th("SwitchPulse: prepare leg latency above threshold") == 0.8
    assert th("SwitchPulse: fulfil leg latency above threshold") == 0.6


def test_participant_alerts_use_configured_thresholds_and_scoped_labels(tmp_path):
    data = {"source": "ledger_db", "participants": ["dfsp-a"], "currencies": ["USD"],
            "warning_pct": 70, "critical_pct": 88, "min_headroom_amount": 5,
            "forecast_window_minutes": 20, "time_to_limit_warning_minutes": 15,
            "responsiveness": {"callback_failure_pct": 15, "callback_min_attempts": 7,
                               "window_minutes": 4, "stuck_reserved_seconds": 55,
                               "stuck_min_transfers": 2},
            "pending_for": {"liquidity_warning": "2m", "liquidity_critical": "1m",
                            "time_to_limit": "1m", "participant_down": "1m", "blind": "2m"},
            "admin_api_url": "SWITCHPULSE_ADMIN_API_URL"}
    rules = {r["title"]: r for r in Renderer(make_cfg(tmp_path, participant_watch=data)).rules()}
    warning = rules["SwitchPulse: participant liquidity warning"]
    assert warning["data"][0]["model"]["format"] == "time_series"
    assert "p.name IN ('dfsp-a')" in warning["data"][0]["model"]["rawSql"]
    assert "pc.currencyId IN ('USD')" in warning["data"][0]["model"]["rawSql"]
    assert warning["labels"]["participant"] == "{{ $labels.participant }}"
    assert rules["SwitchPulse: participant liquidity critical"]["data"][2]["model"]["conditions"][0]["evaluator"]["params"] == [88.0]
    callback = rules["SwitchPulse: participant callback failures"]["data"][0]["model"]["expr"]
    assert ">= 7" in callback


def test_no_data_handling(tmp_path):
    rules = {r["title"]: r for r in Renderer(make_cfg(tmp_path, BASELINE)).rules()}
    for t, r in rules.items():
        if "monitoring blind" in t or "blind" in t.lower():
            assert r["noDataState"] == "Alerting"      # silence is reported
        else:
            assert r["noDataState"] == "OK"            # blind rules cover silence; no duplicate alerts
        assert r["execErrState"] == "Error"
        assert r["data"][1]["model"]["settings"]["mode"] == "dropNN"   # NaN never compares as healthy


def test_team_makes_everything_unique(tmp_path):
    a = Renderer(make_cfg(tmp_path, team="team-a"))
    b = Renderer(make_cfg(tmp_path, team="team-b"))
    assert a.dashboard()["uid"] != b.dashboard()["uid"]
    assert not {r["uid"] for r in a.rules()} & {r["uid"] for r in b.rules()}
    assert a.contact_point()["uid"] != b.contact_point()["uid"]


def test_contact_point_never_contains_secrets(tmp_path):
    cp = Renderer(make_cfg(tmp_path)).contact_point()
    assert cp["settings"]["url"] == "${ALERT_WEBHOOK_URL}"


def test_dashboard_uses_metrics_and_explicit_gaps_without_sql(tmp_path):
    cfg = make_cfg(tmp_path, ledger_db={"enabled": False})
    cfg.d["grafana"]["contact_point"]["mode"] = "default-policy"
    renderer = Renderer(cfg)
    dash, rules = renderer.dashboard(), renderer.rules()
    panels = dash["panels"]
    assert not any("rawSql" in target for panel, target in all_targets(dash))
    assert not any((panel.get("datasource") or {}).get("type") == "mysql" for panel in panels)
    assert {"Failure rate", "Completed transfers", "Failed transfers",
            "Failure rate by corridor (payer → payee)"} <= {panel.get("title") for panel in panels}
    assert all(panel.get("type") == "text" for panel in panels
               if panel.get("title") in {"Failure rate", "Completed transfers", "Failed transfers"})
    assert not any("rawSql" in rule["data"][0]["model"] for rule in rules)
    assert all("notification_settings" not in rule for rule in rules)
    assert {rule["labels"].get("leg") for rule in rules if rule["labels"]["event"] == "latency"} == {
        "prepare", "fulfil"}


def test_optional_phases_are_not_rendered_when_unconfigured(tmp_path):
    cfg = make_cfg(tmp_path)
    cfg.d["metrics"]["phases"] = {}
    dash, rules = Renderer(cfg).dashboard(), Renderer(cfg).rules()
    titles = {panel.get("title") for panel in dash["panels"]}
    assert "Hub processing errors by phase" not in titles
    assert "Slowdown by phase (× its own baseline)" not in titles
    assert "Time spent per phase" not in titles
    assert "SwitchPulse: payment phase slower than baseline" not in {rule["title"] for rule in rules}


def test_service_impact_queries_cover_configured_components_and_flows(tmp_path):
    cfg = make_cfg(tmp_path)
    prom = Prom(cfg["metrics"], cfg["service_impact"])
    state = prom.component_state("10m")
    availability = prom.component_availability()
    restarts = prom.component_restarts("10m")
    for expr in (state, availability, restarts):
        promql_parser.parse(expr)
    for flow in ("discovery", "agreement", "transfer", "settlement"):
        expr = prom.flow_status(flow, "10m")
        promql_parser.parse(expr)
        assert "max by (flow)" in expr
    expected_pairs = {
        f'{component["name"]}|{flow}'
        for component in cfg["service_impact"]["components"] if component["expected"]
        for flow in component["flows"]
    }
    assert len(expected_pairs) == sum(
        len(component["flows"]) for component in cfg["service_impact"]["components"] if component["expected"])
    assert all(component["name"] in availability for component in cfg["service_impact"]["components"]
               if component["expected"])
    for flow in ("discovery", "agreement", "transfer", "settlement"):
        assert f'"$1|{flow}"' in availability
    assert "moja-centralledger-handler-transfer-position" not in state
    assert "absent(" in prom.component_state("10m", "NO DATA")
    assert '"NO DATA"' in prom.component_state("10m", "NO DATA")
    assert "kube_deployment_spec_replicas" in state and "> 0" in state


def test_service_impact_rules_name_scope_and_runbook(tmp_path):
    cfg = make_cfg(tmp_path, ledger_db={"enabled": False})
    cfg.d["grafana"]["contact_point"]["mode"] = "default-policy"
    rules = {rule["title"]: rule for rule in Renderer(cfg).rules()}
    component_down = rules["SwitchPulse: component down"]
    assert component_down["labels"]["component"] == "{{ $labels.component }}"
    assert component_down["labels"]["flow"] == "{{ $labels.flow }}"
    assert component_down["labels"]["namespace"] == "{{ $labels.namespace }}"
    assert component_down["annotations"]["runbook_url"].endswith("#{{ $labels.runbook }}")
    assert {"D", "E", "F", "G", "H", "I"} <= {
        item["refId"] for item in component_down["data"]}
    assert "SwitchPulse: service health feed blind" in rules
    assert "SwitchPulse: flow impaired by component failure" in rules
    assert "SwitchPulse: component degraded or restarting" in rules
    assert "SwitchPulse: probable latency source" not in rules  # no baseline in this fixture
    assert all("rawSql" not in rule["data"][0]["model"] for rule in rules.values())
    assert all("notification_settings" not in rule for rule in rules.values())


def test_service_impact_promql_and_mapping_validation(tmp_path):
    cfg = make_cfg(tmp_path)
    prom = Prom(cfg["metrics"], cfg["service_impact"])
    for expr in (
            prom.istio_p95("moja-account-lookup-service", 0.95, "5m"),
            prom.istio_5xx_pct("5m"),
            prom.probable_sources(
                "5m", BASELINE["values"]["phase_avg_seconds"],
                {"wallet2": 0.05}, {"moja-account-lookup-service": 0.2},
                2, 0.05, 10)):
        if expr:
            promql_parser.parse(expr)
    no_traffic_guard = prom.istio_5xx_pct("5m")
    assert "and (sum by (destination_workload)" in no_traffic_guard

    bad = copy.deepcopy(cfg.d)
    bad["service_impact"]["components"][0]["flows"] = ["unknown"]
    with pytest.raises(ConfigError, match="unknown flow"):
        Config(bad, ROOT)
    bad = copy.deepcopy(cfg.d)
    bad["service_impact"]["components"][0]["runbook"] = ""
    with pytest.raises(ConfigError, match="runbook anchor"):
        Config(bad, ROOT)


def test_runbook_sections_cover_every_configured_component():
    cfg = Config.load(profile="sandbox", root=ROOT)
    with open(os.path.join(ROOT, "docs", "RUNBOOK.md"), encoding="utf-8") as f:
        runbook = f.read()
    for component in cfg["service_impact"]["components"]:
        assert f"## `{component['name']}` {{#{component['runbook']}}}" in runbook


def test_callback_panels_gate_low_attempts_and_show_no_traffic(tmp_path):
    dash = Renderer(make_cfg(tmp_path)).dashboard()
    panels = {panel["title"]: panel for panel in dash["panels"]}
    callback = panels["DFSP response time to hub callbacks"]["targets"][0]["expr"]
    status = panels["Participant responsiveness status"]["targets"][0]["expr"]
    assert ">= 10" in callback
    assert '"Responding"' in status and '"NO TRAFFIC"' in status


def test_prometheus_ratios_are_suppressed_without_traffic(tmp_path):
    cfg = make_cfg(tmp_path)
    prom = Prom(cfg["metrics"])
    average = prom.phase_avg("discovery", "2m")
    callback_failures = prom.callback_failure_pct("5m", 10)
    assert "/ (sum(rate(moja_als_ing_getPartiesByTypeAndID_count[2m])) > 0)" in average
    assert "or on (dest) (0 * sum by (dest)(increase(moja_ml_notification_event_delivery_count[5m])))" \
           in callback_failures
    assert ">= 10" in callback_failures
    assert prom.samples("10m", "prepare") == \
           'sum(increase(moja_ml_tx_transfer_prepare_count{success="true"}[10m]))'


def test_config_validation(tmp_path):
    with pytest.raises(ConfigError):
        make_cfg(tmp_path, team="Bad Team!")
    cfg = make_cfg(tmp_path)
    bad = copy.deepcopy(cfg.d)
    bad["states"]["success"] = ["COMMITTED", "SETTLED"]
    with pytest.raises(ConfigError, match="SETTLED"):
        Config(bad, ROOT)
    bad = copy.deepcopy(cfg.d)
    bad["latency"]["factor"] = 0.9
    with pytest.raises(ConfigError):
        Config(bad, ROOT)
    bad = copy.deepcopy(cfg.d)
    bad["load"]["rate_per_second"] = 50
    with pytest.raises(ConfigError, match="max_rate"):
        Config(bad, ROOT)
    bad = copy.deepcopy(cfg.d)
    bad["participant_watch"]["warning_pct"] = 95
    bad["participant_watch"]["critical_pct"] = 90
    with pytest.raises(ConfigError, match="warning_pct"):
        Config(bad, ROOT)


def test_ready_import_dashboard_is_current_for_sandbox(tmp_path):
    cfg = Config.load(profile="sandbox", root=ROOT)
    rendered = Renderer(cfg).dashboard()
    ready_path = os.path.join(ROOT, "grafana", "switchpulse-dashboard.json")
    with open(ready_path, encoding="utf-8") as f:
        ready = json.load(f)
    assert ready == rendered
    panels = rendered["panels"]
    assert len(panels) == 45
    assert not any((p.get("datasource") or {}).get("type") == "mysql" for p in panels)
    loki_panels = [p for p in panels if (p.get("datasource") or {}).get("type") == "loki"]
    assert len(loki_panels) == 3
    assert all(p["datasource"]["uid"] == "f3441de4-7e0b-4f52-86ed-72aea6d45577"
               for p in loki_panels)
    assert not any(t.get("rawSql") for p in panels for t in p.get("targets", []))


def test_sandbox_render_writes_utf8_dashboard(tmp_path):
    cfg = Config.load(profile="sandbox", root=ROOT)
    paths = Renderer(cfg).write_all(str(tmp_path))
    dashboard_path = next(path for path in paths if path.endswith("dashboard.json"))
    with open(dashboard_path, encoding="utf-8") as f:
        dashboard = json.load(f)
    assert dashboard["title"] == "SwitchPulse — Hub operations (team2)"
    assert not any(name.endswith("contact-point.json") for name in paths)


def test_loki_requires_datasource_uid(tmp_path):
    data = yaml.safe_load(open(os.path.join(ROOT, "config", "switchpulse.yaml")))
    data["grafana"]["prometheus_uid"] = "prom1"
    data["service_impact"]["loki"]["enabled"] = True
    with pytest.raises(ConfigError, match="grafana.loki_uid"):
        Config(data, ROOT)


def test_profiles_overlay():
    cfg = Config.load(profile="local", root=ROOT)
    assert cfg.team == "switchpulse-local" and cfg["grafana"]["mysql_uid"] == "hub-mysql"
    assert cfg["latency"]["factor"] == 2.0         # untouched keys come from the base file
    sandbox = Config.load(profile="sandbox", root=ROOT)
    assert sandbox.team == "team2"
    assert sandbox.folder_uid == "dg69bzj32mnswb"
    assert sandbox["grafana"]["prometheus_uid"] == "3bf3714b-080d-41f7-9420-a94167b41236"
    assert "mysql_uid" not in sandbox["grafana"] and not sandbox["ledger_db"]["enabled"]
    assert sandbox["grafana"]["contact_point"]["mode"] == "default-policy"
    assert sandbox.datasource_uids_set()
