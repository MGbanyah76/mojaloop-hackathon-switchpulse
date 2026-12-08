"""Read-only local web API for the SwitchPulse operations dashboard."""
import argparse
import datetime as dt
import json
import logging
import math
import mimetypes
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from .config import Config, ConfigError, ROOT, load_env_file
from .grafana import Grafana, GrafanaError, frame_rows, frame_scalar
from .queries import Prom

log = logging.getLogger("switchpulse.web")
WEB_ROOT = Path(ROOT) / "web-dashboard"
WEB_DIST = WEB_ROOT / "dist"
GRAFANA_DASHBOARD_URL = (
    "https://grafana.hackathon.paynana.org/d/team2-switchpulse/"
    "switchpulse-e28094-hub-operations-team2?orgId=1&from=now-7d&to=now"
    "&timezone=browser&refresh=10s"
)
RANGE_SECONDS = {"15m": 900, "1h": 3600, "6h": 21600, "24h": 86400}
PARTICIPANTS = ("team2", "wallet2")
LATENCY_WINDOW = "5m"
CALLBACK_WINDOW = "5m"


def _prom_target(uid, ref, expr, range_query=False):
    return {
        "refId": ref,
        "datasource": {"type": "prometheus", "uid": uid},
        "expr": expr,
        "legendFormat": "__auto",
        "editorMode": "code",
        "instant": not range_query,
        "range": range_query,
    }


def _loki_target(uid, expr):
    return {
        "refId": "L",
        "datasource": {"type": "loki", "uid": uid},
        "expr": expr,
        "queryType": "range",
        "editorMode": "code",
        "direction": "backward",
        "maxLines": 50,
        "instant": False,
        "range": True,
    }


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    numeric = float(value)
    return numeric if math.isfinite(numeric) else None


def _row_number(row):
    for key, value in row.items():
        if key.lower() in ("time", "timestamp", "labels", "labeltypes", "id", "tsns"):
            continue
        numeric = _number(value)
        if numeric is not None:
            return numeric
    return None


def _metric_series(frames, resource_label):
    output = {}
    for row in frame_rows(frames):
        resource = row.get(resource_label)
        namespace = row.get("namespace")
        value = _row_number(row)
        if resource and namespace and value is not None:
            output[(str(namespace), str(resource))] = value
    return output


def _parse_time(value):
    if isinstance(value, (int, float)):
        millis = float(value)
        if millis < 100000000000:
            millis *= 1000
        return int(millis)
    if isinstance(value, str):
        try:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return int(parsed.timestamp() * 1000)
    return None


def _safe_log_message(line):
    text = str(line or "")
    text = re.sub(
        r"(?i)(authorization\s*[:=]\s*)(?:bearer\s+)?[^\s,;]+",
        r"\1[redacted]",
        text,
    )
    text = re.sub(
        r"(?i)(access[_ -]?token|refresh[_ -]?token|password|secret|"
        r"private[_ -]?key|client[_ -]?secret)(\s*[:=]\s*|\s+)[^\s,;]+",
        r"\1\2[redacted]",
        text,
    )
    text = re.sub(r"\beyJ[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b", "[redacted-token]", text)
    text = re.sub(
        r"-----BEGIN [^-]+-----.*?-----END [^-]+-----",
        "[redacted-key]",
        text,
        flags=re.DOTALL,
    )
    text = re.sub(r"(?i)(msisdn|phone|mobile)(\s*[:=]\s*)[+\d][\d -]{5,}", r"\1\2[redacted]", text)
    return text[:360]


def _loki_entries(frames):
    entries = []
    seen = set()
    for row in frame_rows(frames):
        labels = row.get("labels") or {}
        if isinstance(labels, str):
            try:
                labels = json.loads(labels)
            except json.JSONDecodeError:
                labels = {}
        if not isinstance(labels, dict):
            labels = {}
        line = row.get("Line") or row.get("line") or ""
        message = _safe_log_message(line)
        timestamp = _parse_time(row.get("Time") or row.get("time"))
        service = labels.get("service_name") or labels.get("app") or "unknown"
        error = re.search(r"(?i)\berrorCode=(\d+)", str(line))
        transfer = re.search(r"(?i)\btransferId=([^\s,;]+)", str(line))
        if timestamp is None and not message:
            continue
        identity = (timestamp, service, message)
        if identity in seen:
            continue
        seen.add(identity)
        lower = message.lower()
        level = "error" if re.search(r"\b(error|fail|reject|exception)\b", lower) else "warning"
        entries.append({
            "timestamp": timestamp,
            "service": str(service),
            "level": level,
            "errorCode": error.group(1) if error else None,
            "transferId": transfer.group(1) if transfer else None,
            "message": message,
        })
    entries.sort(key=lambda item: item["timestamp"] or 0, reverse=True)
    return entries[:50]


def _source_error(error):
    message = str(error)
    status = re.search(r"HTTP (\d{3})", message)
    if "GRAFANA_URL is not set" in message or "set GRAFANA_TOKEN" in message:
        return {
            "status": "BLOCKED",
            "message": "Configure GRAFANA_URL and a read-only GRAFANA_TOKEN on the backend.",
        }
    if status and status.group(1) in ("401", "403"):
        return {
            "status": "BLOCKED",
            "message": "Grafana denied this read. Use a server-side Viewer token with data-source query access.",
        }
    return {
        "status": "ERROR",
        "message": "Grafana could not complete this read. Check the server connection and data-source access.",
    }


def _empty_dashboard(range_name, now_ms, cfg=None):
    participants = [
        {
            "participant": name,
            "status": "NO DATA",
            "callbackAttempts5m": None,
            "callbackFailurePct5m": None,
            "callbackLatencySeconds5m": None,
            "minimumAttemptsForRate": 10,
        }
        for name in PARTICIPANTS
    ]
    services = [
        {
            "name": item["name"],
            "namespace": item["namespace"],
            "kind": item["kind"],
            "flows": item.get("flows", []),
            "mappingStatus": item.get("mapping_status", "unknown"),
            "available": None,
            "desired": None,
            "status": "NO DATA",
        }
        for item in (_components(cfg) if cfg else [])
    ]
    istio_services = [
        {"name": item["name"], "p95LatencySeconds": None, "response5xxPct": None}
        for item in (
            cfg["service_impact"].get("istio", {}).get("workloads", [])
            if cfg else []
        )
    ]
    return {
        "generatedAt": now_ms,
        "lastSuccessfulAt": None,
        "range": range_name,
        "grafanaUrl": GRAFANA_DASHBOARD_URL,
        "sources": {
            "prometheus": {"status": "BLOCKED", "message": "Grafana credentials are not configured on the backend."},
            "loki": {"status": "BLOCKED", "message": "Grafana credentials are not configured on the backend."},
            "alerts": {"status": "BLOCKED", "message": "Grafana credentials are not configured on the backend."},
        },
        "overview": {
            "prepareSamples5m": None,
            "prepareRequestsPerSecond": None,
            "latency": {
                "prepare": {"p50": None, "p95": None, "p99": None},
                "fulfil": {"p50": None, "p95": None, "p99": None},
            },
            "terminalOutcomes": {
                "status": "NO DATA",
                "reason": "No authoritative terminal-transfer outcome telemetry is exposed.",
            },
        },
        "participants": participants,
        "services": services,
        "istioServices": istio_services,
        "performanceTrend": [],
        "logs": [],
        "alerts": [],
    }


def _components(cfg):
    return [
        item for item in cfg["service_impact"].get("components", [])
        if item.get("expected", True)
    ]


def _resource_queries(cfg, prom_uid):
    components = _components(cfg)
    targets = []
    refs = {}
    for kind, label, available_metric, desired_metric in (
        ("deployment", "deployment", "kube_deployment_status_replicas_available",
         "kube_deployment_spec_replicas"),
        ("statefulset", "statefulset", "kube_statefulset_status_replicas_ready",
         "kube_statefulset_replicas"),
    ):
        selected = [item for item in components if item.get("kind") == kind]
        if not selected:
            continue
        names = sorted({item["name"] for item in selected})
        namespaces = sorted({item["namespace"] for item in selected})
        name_re = "^(" + "|".join(names) + ")$"
        namespace_re = "^(" + "|".join(namespaces) + ")$"
        selector = (
            f'{{namespace=~"{Prom._promql_quote(namespace_re)}", '
            f'{label}=~"{Prom._promql_quote(name_re)}"}}'
        )
        for suffix, metric in (("available", available_metric), ("desired", desired_metric)):
            ref = f"{kind}_{suffix}"
            expr = f"max by (namespace, {label}) ({metric}{selector})"
            targets.append(_prom_target(prom_uid, ref, expr))
            refs[(kind, suffix)] = (ref, label)
    return targets, refs


def _service_rows(cfg, prom_results, resource_refs):
    series = {}
    for key, (ref, label) in resource_refs.items():
        series[key] = _metric_series(prom_results.get(ref), label)
    rows = []
    for item in _components(cfg):
        kind = item.get("kind")
        key = (item["namespace"], item["name"])
        available = series.get((kind, "available"), {}).get(key)
        desired = series.get((kind, "desired"), {}).get(key)
        if available is None or desired is None or desired <= 0:
            status = "NO DATA"
        elif available <= 0:
            status = "DOWN"
        elif available < desired:
            status = "WARNING"
        else:
            status = "UP"
        rows.append({
            "name": item["name"],
            "namespace": item["namespace"],
            "kind": kind,
            "flows": item.get("flows", []),
            "mappingStatus": item.get("mapping_status", "unknown"),
            "available": available,
            "desired": desired,
            "status": status,
        })
    return rows


def _participants(prom_results, refs):
    totals = {}
    failures = {}
    latencies = {}
    if refs.get("attempts"):
        for row in frame_rows(prom_results.get(refs["attempts"])):
            dest = row.get("dest")
            value = _row_number(row)
            if dest and value is not None:
                totals[str(dest)] = value
    if refs.get("failures"):
        for row in frame_rows(prom_results.get(refs["failures"])):
            dest = row.get("dest")
            value = _row_number(row)
            if dest and value is not None:
                failures[str(dest)] = value
    if refs.get("latency"):
        for row in frame_rows(prom_results.get(refs["latency"])):
            dest = row.get("dest")
            value = _row_number(row)
            if dest and value is not None:
                latencies[str(dest)] = value
    output = []
    for participant in PARTICIPANTS:
        attempts = totals.get(participant)
        failed = failures.get(participant)
        if attempts is None or attempts <= 0:
            status = "NO RECENT ACTIVITY"
            rate = None
        elif attempts < 10:
            status = "CALLBACK ACTIVITY"
            rate = None
        else:
            status = "CALLBACK ACTIVITY"
            rate = (100 * (failed or 0) / attempts) if failed is not None or attempts > 0 else None
        output.append({
            "participant": participant,
            "status": status,
            "callbackAttempts5m": attempts,
            "callbackFailurePct5m": rate,
            "callbackLatencySeconds5m": latencies.get(participant),
            "minimumAttemptsForRate": 10,
        })
    return output


def _trend_points(results):
    points = {}
    for ref, key in (
        ("trend_prepare_p95", "prepareP95Seconds"),
        ("trend_fulfil_p95", "fulfilP95Seconds"),
        ("trend_prepare_rate", "prepareRequestsPerSecond"),
    ):
        for row in frame_rows(results.get(ref)):
            timestamp = _parse_time(row.get("Time") or row.get("time"))
            value = _row_number(row)
            if timestamp is None or value is None:
                continue
            points.setdefault(timestamp, {"timestamp": timestamp})[key] = value
    return [points[key] for key in sorted(points)]


def _alert_data(grafana, team):
    path = "/api/alertmanager/grafana/api/v2/alerts"
    try:
        response = grafana.get(path, ok=(200, 401, 403, 404))
    except GrafanaError as error:
        return {"source": _source_error(error), "alerts": []}
    if response.status_code in (401, 403):
        return {
            "source": {
                "status": "BLOCKED",
                "message": "Grafana denied alert reads; request read-only alerting API access.",
            },
            "alerts": [],
        }
    if response.status_code == 404:
        return {
            "source": {"status": "NO DATA", "message": "The Grafana alert API is unavailable."},
            "alerts": [],
        }
    try:
        body = response.json()
    except ValueError:
        return {
            "source": {"status": "ERROR", "message": "Grafana returned an invalid alert response."},
            "alerts": [],
        }
    output = []
    for alert in body if isinstance(body, list) else []:
        labels = alert.get("labels") or {}
        if labels.get("team") != team:
            continue
        annotations = alert.get("annotations") or {}
        output.append({
            "name": labels.get("alertname") or "Alert",
            "severity": labels.get("severity") or "unknown",
            "state": (alert.get("status") or {}).get("state") or "firing",
            "startedAt": alert.get("startsAt"),
            "service": labels.get("service") or labels.get("component"),
            "participant": labels.get("participant") or labels.get("dest"),
            "summary": _safe_log_message(annotations.get("summary") or ""),
        })
    return {
        "source": {
            "status": "CONNECTED",
            "message": "Current Grafana alert state was read successfully.",
        },
        "alerts": output,
    }


def build_dashboard_data(cfg, grafana, range_name="1h", now=None):
    """Query verified Prometheus and Loki sources through Grafana's read API."""
    if range_name not in RANGE_SECONDS:
        range_name = "1h"
    now = now or dt.datetime.now(dt.timezone.utc).timestamp()
    now_ms = int(now * 1000)
    start = now - RANGE_SECONDS[range_name]
    data = _empty_dashboard(range_name, now_ms, cfg)
    prom_uid = cfg["grafana"]["prometheus_uid"]
    loki_uid = cfg["grafana"]["loki_uid"]
    prom = Prom(cfg["metrics"], cfg["service_impact"])

    instant_targets = []
    latency_refs = {}
    for leg in ("prepare", "fulfil"):
        for quantile in (0.50, 0.95, 0.99):
            label = int(quantile * 100)
            ref = f"{leg}_p{label}"
            latency_refs[(leg, label)] = ref
            instant_targets.append(
                _prom_target(prom_uid, ref, prom.leg_quantile(leg, quantile, LATENCY_WINDOW))
            )
    instant_targets.extend([
        _prom_target(prom_uid, "prepare_samples", prom.samples(LATENCY_WINDOW, "prepare")),
        _prom_target(prom_uid, "prepare_rate", prom.requests_rate("1m")),
    ])

    participant_re = "^(" + "|".join(PARTICIPANTS) + ")$"
    callback_metric = cfg["metrics"]["callback_delivery"] + "_count"
    callback_selector = f'dest=~"{Prom._promql_quote(participant_re)}"'
    callback_attempts_ref = "callback_attempts"
    callback_failures_ref = "callback_failures"
    callback_latency_ref = "callback_latency"
    callback_average = (
        f'(sum by (dest) (rate({cfg["metrics"]["callback_delivery"]}_sum'
        f'{{{callback_selector}}}[{CALLBACK_WINDOW}])) / '
        f'(sum by (dest) (rate({callback_metric}{{{callback_selector}}}'
        f'[{CALLBACK_WINDOW}])) > 0))'
    )
    callback_volume = (
        f"sum by (dest) (increase({callback_metric}{{{callback_selector}}}[{CALLBACK_WINDOW}]))"
    )
    instant_targets.extend([
        _prom_target(
            prom_uid,
            callback_attempts_ref,
            f"sum by (dest) (increase({callback_metric}{{{callback_selector}}}[{CALLBACK_WINDOW}]))",
        ),
        _prom_target(
            prom_uid,
            callback_failures_ref,
            f'sum by (dest) (increase({callback_metric}{{{callback_selector},success="false"}}[{CALLBACK_WINDOW}]))',
        ),
        _prom_target(
            prom_uid,
            callback_latency_ref,
            f"({callback_average}) and on (dest) ({callback_volume} >= 10)",
        ),
    ])
    resource_targets, resource_refs = _resource_queries(cfg, prom_uid)
    instant_targets.extend(resource_targets)
    istio_refs = {}
    istio_config = cfg["service_impact"].get("istio", {})
    if istio_config.get("enabled"):
        for workload in istio_config.get("workloads", []):
            name = workload["name"]
            suffix = re.sub(r"[^a-zA-Z0-9_]", "_", name)
            p95_ref = f"istio_{suffix}_p95"
            errors_ref = f"istio_{suffix}_5xx"
            istio_refs[name] = (p95_ref, errors_ref)
            instant_targets.extend([
                _prom_target(
                    prom_uid, p95_ref,
                    prom.istio_p95(name, 0.95, LATENCY_WINDOW),
                ),
                _prom_target(
                    prom_uid, errors_ref,
                    prom.istio_5xx_pct(window=LATENCY_WINDOW, workload=name),
                ),
            ])

    range_targets = [
        _prom_target(prom_uid, "trend_prepare_p95",
                     prom.leg_quantile("prepare", 0.95, LATENCY_WINDOW), range_query=True),
        _prom_target(prom_uid, "trend_fulfil_p95",
                     prom.leg_quantile("fulfil", 0.95, LATENCY_WINDOW), range_query=True),
        _prom_target(prom_uid, "trend_prepare_rate",
                     prom.requests_rate("1m"), range_query=True),
    ]
    prom_results = None
    try:
        prom_results = grafana.query(instant_targets, start=now - 300, end=now)
        data["sources"]["prometheus"] = {
            "status": "CONNECTED",
            "message": "Read-only Prometheus queries are available through Grafana.",
        }
        data["lastSuccessfulAt"] = now_ms
        for (leg, quantile), ref in latency_refs.items():
            data["overview"]["latency"][leg][f"p{quantile}"] = frame_scalar(prom_results.get(ref))
        data["overview"]["prepareSamples5m"] = frame_scalar(prom_results.get("prepare_samples"))
        data["overview"]["prepareRequestsPerSecond"] = frame_scalar(prom_results.get("prepare_rate"))
        data["participants"] = _participants(
            prom_results,
            {
                "attempts": callback_attempts_ref,
                "failures": callback_failures_ref,
                "latency": callback_latency_ref,
            },
        )
        data["services"] = _service_rows(cfg, prom_results, resource_refs)
        data["istioServices"] = [
            {
                "name": name,
                "p95LatencySeconds": frame_scalar(prom_results.get(refs[0])),
                "response5xxPct": frame_scalar(prom_results.get(refs[1])),
            }
            for name, refs in istio_refs.items()
        ]
        try:
            range_results = grafana.query(range_targets, start=start, end=now)
            data["performanceTrend"] = _trend_points(range_results)
        except GrafanaError as error:
            data["trendError"] = _source_error(error)["message"]
    except GrafanaError as error:
        data["sources"]["prometheus"] = _source_error(error)
        data["participants"] = [
            {"participant": name, "status": "NO DATA", "callbackAttempts5m": None,
             "callbackFailurePct5m": None, "callbackLatencySeconds5m": None,
             "minimumAttemptsForRate": 10}
            for name in PARTICIPANTS
        ]
        data["services"] = [
            {
                "name": item["name"], "namespace": item["namespace"], "kind": item["kind"],
                "flows": item.get("flows", []), "mappingStatus": item.get("mapping_status", "unknown"),
                "available": None, "desired": None, "status": "NO DATA",
            }
            for item in _components(cfg)
        ]
        data["istioServices"] = []

    try:
        logql = (
            '{namespace="mojaloop", service_name!=""} |~ "(?i)(error|warn|fail|reject)"'
        )
        loki_results = grafana.query([_loki_target(loki_uid, logql)], start=start, end=now)
        data["logs"] = _loki_entries(loki_results.get("L"))
        data["sources"]["loki"] = {
            "status": "CONNECTED",
            "message": (
                "No matching diagnostic logs in the selected range."
                if not data["logs"] else "Read-only Loki queries are available through Grafana."
            ),
        }
        data["lastSuccessfulAt"] = now_ms
    except GrafanaError as error:
        data["sources"]["loki"] = _source_error(error)

    alert_data = _alert_data(grafana, cfg.team)
    data["sources"]["alerts"] = alert_data["source"]
    data["alerts"] = alert_data["alerts"]
    data["overview"]["terminalOutcomes"] = {
        "status": "NO DATA",
        "reason": (
            "The available prepare/fulfil metrics are not complete terminal outcomes. "
            "A per-transfer COMMITTED/FAILED counter or structured state-transition stream is required."
        ),
    }
    return data


def _handler(cfg):
    class SwitchPulseHandler(BaseHTTPRequestHandler):
        server_version = "SwitchPulseWeb/1.0"

        def _json(self, body, status=200):
            encoded = json.dumps(body, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(encoded)

        def _static(self, path):
            if not WEB_DIST.is_dir():
                self._json({
                    "error": "Frontend build not found.",
                    "next": "Run npm run build in switchpulse/web-dashboard.",
                }, 503)
                return
            requested = unquote(path.lstrip("/")) or "index.html"
            target = (WEB_DIST / requested).resolve()
            try:
                target.relative_to(WEB_DIST.resolve())
            except ValueError:
                self.send_error(404)
                return
            if not target.is_file():
                target = WEB_DIST / "index.html"
            if not target.is_file():
                self.send_error(404)
                return
            content = target.read_bytes()
            content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self):
            parsed = urlsplit(self.path)
            if parsed.path == "/api/health":
                self._json({"status": "ok"})
                return
            if parsed.path == "/api/dashboard":
                try:
                    query = parse_qs(parsed.query)
                    range_name = query.get("range", ["1h"])[0]
                    grafana = Grafana()
                except GrafanaError as error:
                    body = _empty_dashboard(
                        "1h",
                        int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000),
                        cfg,
                    )
                    blocked = _source_error(error)
                    body["sources"] = {"prometheus": blocked, "loki": blocked, "alerts": blocked}
                    self._json(body)
                    return
                self._json(build_dashboard_data(cfg, grafana, range_name=range_name))
                return
            if parsed.path.startswith("/api/"):
                self._json({"error": "Not found"}, 404)
                return
            self._static(parsed.path)

        def log_message(self, fmt, *args):
            log.info("%s - %s", self.address_string(), fmt % args)

    return SwitchPulseHandler


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=os.environ.get("SWITCHPULSE_PROFILE", "sandbox"))
    parser.add_argument("--config")
    parser.add_argument("--env-file", default=str(Path(ROOT) / ".env"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    load_env_file(args.env_file)
    try:
        cfg = Config.load(args.config, args.profile, ROOT)
    except ConfigError as error:
        parser.error(str(error))
    server = ThreadingHTTPServer((args.host, args.port), _handler(cfg))
    log.info("SwitchPulse API listening at http://%s:%s", args.host, args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log.info("Stopping SwitchPulse API")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
