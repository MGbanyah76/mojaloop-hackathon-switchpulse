"""Loads config/switchpulse.yaml, an optional profile overlay and the baseline file."""
import copy
import os
import re

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ConfigError(Exception):
    pass


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_env_file(path):
    """Minimal .env reader (KEY=VALUE lines). Real environment variables win."""
    if not path or not os.path.exists(path):
        return
    for line in open(path):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _minutes(text):
    m = re.fullmatch(r"(\d+)\s*([smh])", str(text).strip())
    if not m:
        raise ConfigError(f"duration must look like 30s, 1m or 2h, got {text!r}")
    return m.group(0)


class Config:
    def __init__(self, data, root=ROOT):
        self.d = data
        self.root = root
        self._validate()
        self.baseline = self._load_baseline()

    @classmethod
    def load(cls, path=None, profile=None, root=ROOT):
        path = path or os.path.join(root, "config", "switchpulse.yaml")
        if not os.path.exists(path):
            raise ConfigError(f"config file not found: {path}")
        data = yaml.safe_load(open(path)) or {}
        if profile:
            ppath = os.path.join(os.path.dirname(path), f"{profile}.yaml")
            if not os.path.exists(ppath):
                raise ConfigError(f"profile file not found: {ppath}")
            data = _merge(data, yaml.safe_load(open(ppath)) or {})
        if not data.get("ledger_db", {}).get("enabled", True):
            data.get("grafana", {}).pop("mysql_uid", None)
        return cls(data, root)

    # ------------------------------------------------------------------ access
    def __getitem__(self, key):
        return self.d[key]

    @property
    def team(self):
        return self.d["team"]

    @property
    def dashboard_uid(self):
        return f"{self.team}-switchpulse"[:40]

    @property
    def folder_uid(self):
        return self.d["grafana"].get("folder_uid") or f"{self.team}-switchpulse-folder"[:40]

    @property
    def rule_group(self):
        return f"switchpulse-{self.team}"

    def path(self, rel):
        return rel if os.path.isabs(rel) else os.path.join(self.root, rel)

    # --------------------------------------------------------------- thresholds
    def failure_threshold(self):
        f = self.d["failure_rate"]
        base = self.baseline_value("failure_pct")
        if base is None:
            return float(f["min_threshold_pct"])
        return max(float(f["min_threshold_pct"]), base + float(f["margin_pct"]))

    def latency_baseline_value(self, leg):
        if not self.baseline:
            return None
        values = self.baseline.get("values", {})
        leg_values = values.get("p95_seconds_by_leg") or {}
        value = leg_values.get(leg)
        if value is None and leg == "prepare":
            value = values.get("p95_seconds")
        return None if value is None else float(value)

    def latency_threshold(self, leg="prepare"):
        lat = self.d["latency"]
        base = self.latency_baseline_value(leg)
        if base is None:
            return float(lat["min_threshold_seconds"])
        return max(float(lat["min_threshold_seconds"]), base * float(lat["factor"]))

    def baseline_value(self, key):
        if not self.baseline:
            return None
        v = self.baseline.get("values", {}).get(key)
        return None if v is None else float(v)

    def phase_baselines(self):
        if not self.baseline:
            return {}
        return {k: float(v) for k, v in (self.baseline.get("values", {}).get("phase_avg_seconds") or {}).items()
                if v is not None}

    # -------------------------------------------------------------- internals
    def _load_baseline(self):
        p = self.path(self.d["baseline"]["file"])
        if not os.path.exists(p):
            return None
        return yaml.safe_load(open(p)) or None

    def _validate(self):
        req = ["team", "grafana", "metrics", "baseline", "failure_rate", "latency", "blind", "states", "load",
               "participant_watch", "ledger_db", "service_impact"]
        missing = [k for k in req if k not in self.d]
        if missing:
            raise ConfigError(f"missing sections in config: {', '.join(missing)}")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,23}", str(self.d["team"])):
            raise ConfigError("team must be 1-24 lowercase letters, digits or dashes")
        if not isinstance(self.d["ledger_db"].get("enabled"), bool):
            raise ConfigError("ledger_db.enabled must be true or false")
        cp = self.d["grafana"].get("contact_point", {})
        if cp.get("mode", "create") not in ("create", "existing", "default-policy"):
            raise ConfigError("grafana.contact_point.mode must be create, existing or default-policy")
        if cp.get("mode", "create") != "default-policy" and not cp.get("name"):
            raise ConfigError("grafana.contact_point.name is required unless mode is default-policy")
        metrics = self.d["metrics"]
        legs = metrics.get("latency_legs")
        if not isinstance(legs, list) or not legs:
            raise ConfigError("metrics.latency_legs must be a non-empty list")
        leg_names = [leg.get("name") for leg in legs if isinstance(leg, dict)]
        if len(leg_names) != len(legs) or any(
                not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", name) for name in leg_names):
            raise ConfigError("each metrics.latency_legs item needs a valid name and metric")
        if len(set(leg_names)) != len(leg_names):
            raise ConfigError("metrics.latency_legs names must be unique")
        if "prepare" not in leg_names:
            raise ConfigError("metrics.latency_legs must include the prepare leg")
        if any(not isinstance(leg.get("metric"), str) or not leg["metric"] for leg in legs):
            raise ConfigError("each metrics.latency_legs item needs a metric name")
        if not isinstance(metrics.get("phases", {}), dict):
            raise ConfigError("metrics.phases must be a mapping")
        f, lat = self.d["failure_rate"], self.d["latency"]
        for k in ("min_threshold_pct", "margin_pct"):
            if not 0 <= float(f[k]) <= 100:
                raise ConfigError(f"failure_rate.{k} must be between 0 and 100")
        if float(lat["factor"]) <= 1 or float(lat["phase_factor"]) <= 1:
            raise ConfigError("latency factors must be greater than 1")
        if not 0 < float(lat["quantile"]) < 1:
            raise ConfigError("latency.quantile must be between 0 and 1")
        for sect in (f, lat, self.d["blind"]):
            _minutes(sect["pending_for"])
        if "COMMITTED" not in self.d["states"]["success"]:
            raise ConfigError("states.success must contain COMMITTED")
        if "SETTLED" in self.d["states"]["success"]:
            # SETTLED is written at settlement time, long after the transfer;
            # counting it would add old transfers to the current window.
            raise ConfigError("states.success must not contain SETTLED (it is written at settlement time)")
        ld = self.d["load"]
        if float(ld["rate_per_second"]) > float(ld["max_rate_per_second"]):
            raise ConfigError("load.rate_per_second is above load.max_rate_per_second")
        pw = self.d["participant_watch"]
        if pw.get("source") not in ("ledger_db", "admin_api"):
            raise ConfigError("participant_watch.source must be ledger_db or admin_api")
        if not isinstance(pw.get("participants"), list) or not isinstance(pw.get("currencies"), list):
            raise ConfigError("participant_watch.participants and currencies must be lists")
        if not pw["currencies"]:
            raise ConfigError("participant_watch.currencies must not be empty")
        warning = float(pw["warning_pct"])
        critical = float(pw["critical_pct"])
        if not 0 < warning < critical <= 100:
            raise ConfigError("participant_watch warning_pct and critical_pct must satisfy 0 < warning < critical <= 100")
        if int(pw["forecast_window_minutes"]) < 1 or int(pw["time_to_limit_warning_minutes"]) < 0:
            raise ConfigError("participant_watch forecast/time-to-limit windows are invalid")
        resp = pw["responsiveness"]
        if not 0 <= float(resp["callback_failure_pct"]) <= 100:
            raise ConfigError("participant_watch.callback_failure_pct must be between 0 and 100")
        if int(resp["callback_min_attempts"]) < 1 or int(resp["stuck_min_transfers"]) < 1:
            raise ConfigError("participant_watch minimum attempt/transfer counts must be at least 1")
        if int(resp["window_minutes"]) < 1 or int(resp["stuck_reserved_seconds"]) < 1:
            raise ConfigError("participant_watch responsiveness windows are invalid")
        for text in pw["pending_for"].values():
            _minutes(text)
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", str(pw["admin_api_url"])):
            raise ConfigError("participant_watch.admin_api_url must be an environment variable name")
        self._validate_service_impact()

    def _validate_service_impact(self):
        impact = self.d["service_impact"]
        if not isinstance(impact.get("enabled"), bool):
            raise ConfigError("service_impact.enabled must be true or false")
        if not isinstance(impact.get("namespace"), str) or not impact["namespace"]:
            raise ConfigError("service_impact.namespace must be a non-empty string")
        if not isinstance(impact.get("runbook_base_url"), str) or not impact["runbook_base_url"].startswith(("https://", "/")):
            raise ConfigError("service_impact.runbook_base_url must be an https URL or absolute path")
        for key in ("restart_window", "blind_pending_for", "down_pending_for", "degraded_pending_for"):
            _minutes(impact[key])

        valid_flows = {"discovery", "agreement", "transfer", "settlement"}
        components = impact.get("components")
        if not isinstance(components, list) or not components:
            raise ConfigError("service_impact.components must be a non-empty list")
        ids = set()
        for component in components:
            name = component.get("name")
            kind = component.get("kind")
            if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
                raise ConfigError("each service_impact component needs a valid name")
            if name in ids:
                raise ConfigError(f"service_impact component names must be unique: {name}")
            ids.add(name)
            if kind not in ("deployment", "statefulset"):
                raise ConfigError(f"service_impact component {name} kind must be deployment or statefulset")
            if not isinstance(component.get("namespace"), str) or not component["namespace"]:
                raise ConfigError(f"service_impact component {name} needs a namespace")
            flows = component.get("flows")
            if not isinstance(flows, list) or not flows:
                raise ConfigError(f"service_impact component {name} must map to at least one flow")
            unknown = sorted(set(flows) - valid_flows)
            if unknown:
                raise ConfigError(f"service_impact component {name} has unknown flow(s): {', '.join(unknown)}")
            if component.get("severity") not in ("critical", "warning"):
                raise ConfigError(f"service_impact component {name} severity must be critical or warning")
            if not isinstance(component.get("runbook"), str) or not re.fullmatch(
                    r"[a-z0-9][a-z0-9-]*", component["runbook"]):
                raise ConfigError(f"service_impact component {name} needs a valid runbook anchor")
            if component.get("mapping_status") not in ("verified", "assumed"):
                raise ConfigError(f"service_impact component {name} mapping_status must be verified or assumed")
            if not isinstance(component.get("expected"), bool):
                raise ConfigError(f"service_impact component {name} expected must be true or false")

        sources = impact.get("latency_sources", {})
        phase_sources = sources.get("phases", {})
        if not isinstance(phase_sources, dict):
            raise ConfigError("service_impact.latency_sources.phases must be a mapping")
        unknown_phases = sorted(set(phase_sources) - {"discovery", "transfer_prepare", "transfer_fulfil"})
        if unknown_phases:
            raise ConfigError(f"service_impact latency source has unknown phase(s): {', '.join(unknown_phases)}")
        source_components = set(phase_sources.values())
        callback_component = sources.get("callback_component")
        if callback_component:
            source_components.add(callback_component)
        unknown_components = sorted(source_components - ids)
        if unknown_components:
            raise ConfigError(f"service_impact latency source references unknown component(s): {', '.join(unknown_components)}")

        istio = impact.get("istio", {})
        if not isinstance(istio.get("enabled"), bool):
            raise ConfigError("service_impact.istio.enabled must be true or false")
        workloads = istio.get("workloads", [])
        if not isinstance(workloads, list):
            raise ConfigError("service_impact.istio.workloads must be a list")
        workload_names = set()
        for workload in workloads:
            name = workload.get("name")
            component = workload.get("component")
            if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
                raise ConfigError("each service_impact Istio workload needs a valid name")
            if name in workload_names:
                raise ConfigError(f"service_impact Istio workload names must be unique: {name}")
            workload_names.add(name)
            if component not in ids:
                raise ConfigError(f"service_impact Istio workload {name} references unknown component {component}")
        loki = impact.get("loki", {})
        if not isinstance(loki.get("enabled"), bool):
            raise ConfigError("service_impact.loki.enabled must be true or false")
        if loki["enabled"] and not self.d["grafana"].get("loki_uid"):
            raise ConfigError("grafana.loki_uid is required when service_impact.loki.enabled is true")

    def datasource_uids_set(self):
        g = self.d["grafana"]
        keys = ("prometheus_uid", "mysql_uid") if self.d["ledger_db"]["enabled"] else ("prometheus_uid",)
        return all(g.get(k) and g[k] != "CHANGE_ME" for k in keys)
