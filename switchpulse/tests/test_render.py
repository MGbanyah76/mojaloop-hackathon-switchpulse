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
from pulse.render import Renderer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

BASELINE = {"window": {"start_utc": "2026-12-07 10:00:00", "end_utc": "2026-12-07 10:20:00", "minutes": 20},
            "values": {"finished_transfers": 1200, "failure_pct": 1.0, "p95_seconds": 0.4, "p50_seconds": 0.2,
                       "callback_avg_seconds": 0.05,
                       "phase_avg_seconds": {"discovery": 0.03, "agreement": 0.04, "transfer_prepare": 0.08,
                                             "ledger_position": 0.01, "transfer_fulfil": 0.06}}}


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
    assert cfg.latency_threshold() == 0.8        # baseline 0.4 s x factor 2
    rules = {r["title"]: r for r in Renderer(cfg).rules()}
    th = lambda t: rules[t]["data"][2]["model"]["conditions"][0]["evaluator"]["params"][0]  # noqa: E731
    assert th("SwitchPulse: transfer failure rate above threshold") == 6.0
    assert th("SwitchPulse: transfer latency above threshold") == 0.8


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


def test_ready_import_dashboard_is_current(tmp_path):
    cfg = Config.load(profile="local", root=ROOT)
    rendered = Renderer(cfg).dashboard()
    ready_path = os.path.join(ROOT, "grafana", "switchpulse-dashboard.json")
    with open(ready_path, encoding="utf-8") as f:
        ready = json.load(f)
    assert ready == rendered


def test_profiles_overlay():
    cfg = Config.load(profile="local", root=ROOT)
    assert cfg.team == "switchpulse-local" and cfg["grafana"]["mysql_uid"] == "hub-mysql"
    assert cfg["latency"]["factor"] == 2.0         # untouched keys come from the base file
