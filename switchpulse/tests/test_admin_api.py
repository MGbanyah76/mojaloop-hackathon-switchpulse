import os

import promql_parser
import yaml

from pulse.commands import _api_items, _participant_snapshot_differences
from pulse.config import Config
from pulse.queries import Prom
from pulse.render import Renderer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_admin_api_items_accept_wrapped_and_direct_responses():
    assert _api_items({"data": {"participants": [{"name": "dfsp"}]}}, "participants") == [{"name": "dfsp"}]
    assert _api_items([{"currency": "USD"}], "accounts") == [{"currency": "USD"}]


def test_cross_source_check_compares_values_and_detects_missing_rows():
    ledger = [{"participant": "dfsp", "currency": "USD", "position_value": 5,
               "reserved_value": 1, "ndc": 10, "liquidity_cover": -12}]
    matching = {"dfsp": {"USD": {"position_value": 5.005, "reserved_value": 1,
                                 "ndc": 10, "settlement_value": 12}}}
    assert _participant_snapshot_differences(ledger, matching) == []

    changed = {"dfsp": {"EUR": {"position_value": 0}}}
    differences = _participant_snapshot_differences(ledger, changed)
    assert any("dfsp/USD missing from admin_api" in item for item in differences)
    assert any("dfsp/EUR missing from ledger" in item for item in differences)


def test_admin_api_dashboard_and_baseline_promql_are_valid(tmp_path):
    data = yaml.safe_load(open(os.path.join(ROOT, "config", "switchpulse.yaml")))
    data["grafana"]["prometheus_uid"] = "prom1"
    data["grafana"]["mysql_uid"] = "my1"
    data["participant_watch"]["source"] = "admin_api"
    data["baseline"]["file"] = str(tmp_path / "baseline.yaml")
    cfg = Config(data, ROOT)
    renderer = Renderer(cfg)
    expressions = [
        target["expr"]
        for panel in renderer.dashboard()["panels"]
        for target in panel.get("targets", [])
        if "expr" in target
    ]
    expressions += [rule["data"][0]["model"]["expr"] for rule in renderer.rules()
                    if "expr" in rule["data"][0]["model"]]
    expressions.append("deriv(hub_participant_position[20m]) * 60")
    for expression in expressions:
        promql_parser.parse(expression)
    assert any("hub_participant_headroom" in expression for expression in expressions)
    assert any("hub_participant_minutes_to_limit" in expression for expression in expressions)
