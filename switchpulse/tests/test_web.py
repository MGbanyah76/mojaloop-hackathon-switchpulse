import json
import os

import promql_parser

from pulse.config import Config
from pulse.grafana import GrafanaError
from pulse.web import _empty_dashboard, _safe_log_message, build_dashboard_data

ROOT = os.path.dirname(os.path.dirname(__file__))


def _scalar(value, labels=None):
    field = {"name": "Value", "type": "number"}
    if labels:
        field["labels"] = labels
    return [{
        "schema": {"fields": [field]},
        "data": {"values": [[value]]},
    }]


def _time_series(value, timestamp, labels=None):
    value_field = {"name": "Value", "type": "number"}
    if labels:
        value_field["labels"] = labels
    return [{
        "schema": {"fields": [
            {"name": "Time", "type": "time"},
            value_field,
        ]},
        "data": {"values": [[timestamp], [value]]},
    }]


def _loki_frame(line, timestamp):
    labels = {"namespace": "mojaloop", "service_name": "centralledger-handler-transfer-prepare"}
    return [{
        "schema": {"fields": [
            {"name": "labels", "type": "other"},
            {"name": "Time", "type": "time"},
            {"name": "Line", "type": "string"},
        ]},
        "data": {"values": [[json.dumps(labels)], [timestamp], [line]]},
    }]


class _Response:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self._body = body

    def json(self):
        return self._body


class _Grafana:
    def __init__(self, now_ms, fail_prometheus=False, include_logs=True, alerts=None):
        self.now_ms = now_ms
        self.fail_prometheus = fail_prometheus
        self.include_logs = include_logs
        self.alerts = alerts or []
        self.prom_queries = []

    def query(self, queries, start=None, end=None):
        source_type = queries[0]["datasource"]["type"]
        if source_type == "loki":
            if not self.include_logs:
                return {"L": []}
            line = "errorCode=3100 transferId=tx-test Authorization: Bearer eyJsecret"
            return {"L": _loki_frame(line, self.now_ms)}
        self.prom_queries.extend(queries)
        if self.fail_prometheus:
            raise GrafanaError("POST /api/ds/query: HTTP 403 forbidden")

        results = {}
        for query in queries:
            ref = query["refId"]
            if ref.startswith("prepare_p") or ref.startswith("fulfil_p"):
                quantile = ref.rsplit("p", 1)[1]
                value = {"50": 0.08, "95": 0.12, "99": 0.2}[quantile]
                results[ref] = _scalar(value)
            elif ref == "prepare_samples":
                results[ref] = _scalar(0)
            elif ref == "prepare_rate":
                results[ref] = _scalar(0)
            elif ref == "callback_attempts":
                results[ref] = (
                    _scalar(10, {"dest": "team2"})
                    + _scalar(0, {"dest": "wallet2"})
                )
            elif ref == "callback_failures":
                results[ref] = _scalar(2, {"dest": "team2"})
            elif ref == "callback_latency":
                results[ref] = _scalar(0.35, {"dest": "team2"})
            elif ref in ("deployment_available", "deployment_desired"):
                value = 1 if ref.endswith("available") else 1
                results[ref] = _scalar(value, {
                    "namespace": "mojaloop",
                    "deployment": "moja-account-lookup-service",
                })
            elif ref.startswith("trend_prepare_p95"):
                results[ref] = _time_series(0.12, self.now_ms)
            elif ref.startswith("trend_fulfil_p95"):
                results[ref] = _time_series(0.2, self.now_ms)
            elif ref.startswith("trend_prepare_rate"):
                results[ref] = _time_series(0.5, self.now_ms)
            else:
                results[ref] = []
        return results

    def get(self, path, ok=(200,)):
        return _Response(200, self.alerts)


def test_web_dashboard_uses_real_metric_shapes_and_preserves_no_data():
    cfg = Config.load(profile="sandbox", root=ROOT)
    now_ms = 1_767_000_000_000
    grafana = _Grafana(
        now_ms,
        alerts=[
            {
                "labels": {"team": "team2", "alertname": "team2 test alert", "severity": "warning"},
                "annotations": {"summary": "Team 2 service has a test alert."},
                "startsAt": "2026-01-01T00:00:00Z",
                "status": {"state": "firing"},
            },
            {
                "labels": {"team": "team3", "alertname": "other team alert"},
                "annotations": {"summary": "Must not be exposed."},
            },
        ],
    )
    data = build_dashboard_data(cfg, grafana, range_name="1h", now=now_ms / 1000)

    assert data["sources"]["prometheus"]["status"] == "CONNECTED"
    assert data["sources"]["loki"]["status"] == "CONNECTED"
    assert data["overview"]["latency"]["prepare"]["p95"] == 0.12
    assert data["overview"]["prepareSamples5m"] == 0
    assert data["overview"]["terminalOutcomes"]["status"] == "NO DATA"
    assert data["participants"][0]["callbackFailurePct5m"] == 20
    assert data["participants"][0]["callbackLatencySeconds5m"] == 0.35
    assert data["participants"][1]["status"] == "NO RECENT ACTIVITY"
    assert data["services"][0]["status"] == "UP"
    assert data["performanceTrend"][0]["prepareP95Seconds"] == 0.12
    assert data["logs"][0]["errorCode"] == "3100"
    assert "Authorization: [redacted]" in data["logs"][0]["message"]
    assert "eyJsecret" not in data["logs"][0]["message"]
    assert [alert["name"] for alert in data["alerts"]] == ["team2 test alert"]
    for query in grafana.prom_queries:
        promql_parser.parse(query["expr"])


def test_prometheus_failure_does_not_hide_loki_data():
    cfg = Config.load(profile="sandbox", root=ROOT)
    now_ms = 1_767_000_000_000
    data = build_dashboard_data(
        cfg,
        _Grafana(now_ms, fail_prometheus=True),
        range_name="1h",
        now=now_ms / 1000,
    )

    assert data["sources"]["prometheus"]["status"] == "BLOCKED"
    assert data["sources"]["loki"]["status"] == "CONNECTED"
    assert data["logs"][0]["errorCode"] == "3100"
    assert all(service["status"] == "NO DATA" for service in data["services"])


def test_log_redaction_masks_credentials_and_phone_fields():
    message = _safe_log_message(
        "password=hunter2 access_token=abc msisdn=9883877143"
    )

    assert "hunter2" not in message
    assert "abc" not in message
    assert "9883877143" not in message
    assert "[redacted]" in message


def test_missing_credentials_still_show_configured_participants_and_services_as_no_data():
    cfg = Config.load(profile="sandbox", root=ROOT)
    data = _empty_dashboard("1h", 1_767_000_000_000, cfg)

    assert [item["participant"] for item in data["participants"]] == ["team2", "wallet2"]
    assert all(item["status"] == "NO DATA" for item in data["participants"])
    assert data["services"]
    assert all(item["status"] == "NO DATA" for item in data["services"])
    assert data["istioServices"]
