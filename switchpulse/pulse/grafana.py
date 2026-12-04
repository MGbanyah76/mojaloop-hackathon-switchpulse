"""Small Grafana HTTP API client (read data, deploy dashboard, contact point and rules).

Authentication, from the environment:
  GRAFANA_URL     e.g. https://grafana.hackathon.paynana.org
  GRAFANA_TOKEN   service-account token (preferred), or
  GRAFANA_USER / GRAFANA_PASSWORD   basic auth (local Grafana only)
"""
import logging
import os
import time

import requests

log = logging.getLogger("switchpulse.grafana")


class GrafanaError(Exception):
    pass


class Grafana:
    def __init__(self, url=None, token=None, user=None, password=None, timeout=30, session=None):
        self.url = (url or os.environ.get("GRAFANA_URL") or "").rstrip("/")
        if not self.url:
            raise GrafanaError("GRAFANA_URL is not set")
        self.s = session or requests.Session()
        token = token or os.environ.get("GRAFANA_TOKEN")
        user = user or os.environ.get("GRAFANA_USER")
        password = password or os.environ.get("GRAFANA_PASSWORD")
        if token:
            self.s.headers["Authorization"] = f"Bearer {token}"
        elif user and password:
            self.s.auth = (user, password)
        else:
            raise GrafanaError("set GRAFANA_TOKEN (or GRAFANA_USER and GRAFANA_PASSWORD)")
        self.s.headers["Content-Type"] = "application/json"
        self.timeout = timeout

    # ------------------------------------------------------------------ http
    def _req(self, method, path, ok=(200,), **kw):
        try:
            r = self.s.request(method, self.url + path, timeout=self.timeout, **kw)
        except requests.RequestException as e:
            raise GrafanaError(f"{method} {path}: cannot reach Grafana ({e})") from e
        if r.status_code not in ok:
            detail = r.text[:300].replace("\n", " ")
            raise GrafanaError(f"{method} {path}: HTTP {r.status_code} {detail}")
        return r

    def get(self, path, ok=(200,)):
        return self._req("GET", path, ok=ok)

    # ------------------------------------------------------------- reading
    def health(self):
        return self.get("/api/health").json()

    def can_auth(self):
        self.get("/api/search?limit=1")
        return True

    def datasources(self):
        return self.get("/api/datasources").json()

    def query(self, queries, start=None, end=None):
        """POST /api/ds/query. `queries` items need refId and datasource {uid,type}.
        start/end: epoch seconds (default: last 5 minutes)."""
        end = end or time.time()
        start = start or end - 300
        body = {"queries": [dict(q, intervalMs=q.get("intervalMs", 15000), maxDataPoints=q.get("maxDataPoints", 1000))
                            for q in queries],
                "from": str(int(start * 1000)), "to": str(int(end * 1000))}
        res = self._req("POST", "/api/ds/query", ok=(200, 207, 400, 500), json=body).json()
        out = {}
        for ref, r in res.get("results", {}).items():
            if r.get("error"):
                raise GrafanaError(f"query {ref} failed: {r['error']}")
            out[ref] = r.get("frames", [])
        if not out and res.get("message"):
            raise GrafanaError(f"query failed: {res['message']}")
        return out

    def prom_names(self, ds_uid):
        """All metric names known to a Prometheus data source."""
        for path in (f"/api/datasources/uid/{ds_uid}/resources/api/v1/label/__name__/values",
                     f"/api/datasources/proxy/uid/{ds_uid}/api/v1/label/__name__/values"):
            r = self._req("GET", path, ok=(200, 404, 405))
            if r.status_code == 200:
                return set(r.json().get("data", []))
        raise GrafanaError("could not list metric names through Grafana")

    # ------------------------------------------------------------- writing
    def ensure_folder(self, uid, title):
        r = self._req("GET", f"/api/folders/{uid}", ok=(200, 404))
        if r.status_code == 200:
            return "exists"
        self._req("POST", "/api/folders", ok=(200,), json={"uid": uid, "title": title})
        return "created"

    def put_dashboard(self, dashboard, folder_uid, message):
        body = {"dashboard": dashboard, "folderUid": folder_uid, "overwrite": True, "message": message}
        return self._req("POST", "/api/dashboards/db", ok=(200,), json=body).json()

    def upsert_contact_point(self, cp):
        hdr = {"X-Disable-Provenance": "true"}   # keep it editable in the Grafana UI
        existing = self.get("/api/v1/provisioning/contact-points").json()
        if any(c.get("uid") == cp["uid"] for c in existing):
            self._req("PUT", f"/api/v1/provisioning/contact-points/{cp['uid']}", ok=(200, 202), json=cp, headers=hdr)
            return "updated"
        self._req("POST", "/api/v1/provisioning/contact-points", ok=(200, 201, 202), json=cp, headers=hdr)
        return "created"

    def upsert_rule(self, rule):
        hdr = {"X-Disable-Provenance": "true"}
        r = self._req("GET", f"/api/v1/provisioning/alert-rules/{rule['uid']}", ok=(200, 404))
        if r.status_code == 200:
            self._req("PUT", f"/api/v1/provisioning/alert-rules/{rule['uid']}", ok=(200,), json=rule, headers=hdr)
            return "updated"
        self._req("POST", "/api/v1/provisioning/alert-rules", ok=(200, 201), json=rule, headers=hdr)
        return "created"

    def set_group_interval(self, folder_uid, group, seconds):
        path = f"/api/v1/provisioning/folder/{folder_uid}/rule-groups/{group}"
        g = self.get(path).json()
        g["interval"] = int(seconds)
        self._req("PUT", path, ok=(200,), json=g, headers={"X-Disable-Provenance": "true"})

    def delete_rule(self, uid):
        self._req("DELETE", f"/api/v1/provisioning/alert-rules/{uid}", ok=(200, 204, 404))


# ---------------------------------------------------------------- frames
def frame_rows(frames):
    """Turn data frames (columnar) into a list of row dicts. Labels on value
    fields are added as columns."""
    rows = []
    for fr in frames or []:
        fields = fr.get("schema", {}).get("fields", [])
        values = fr.get("data", {}).get("values", [])
        if not fields or not values:
            continue
        labels = {}
        for f in fields:
            labels.update(f.get("labels") or {})
        n = max(len(v) for v in values)
        for i in range(n):
            row = dict(labels)
            for f, col in zip(fields, values):
                name = f.get("config", {}).get("displayNameFromDS") or f.get("name")
                row[name] = col[i] if i < len(col) else None
            rows.append(row)
    return rows


def frame_scalar(frames):
    """Last numeric value of the first value field (Prometheus instant queries).
    Returns None when there is no data or the value is NaN."""
    for fr in frames or []:
        fields = fr.get("schema", {}).get("fields", [])
        values = fr.get("data", {}).get("values", [])
        for f, col in zip(fields, values):
            if f.get("type") in ("time",) or f.get("name") in ("Time", "time"):
                continue
            for v in reversed(col or []):
                if isinstance(v, (int, float)) and v == v:   # v == v is False for NaN
                    return float(v)
    return None


def frame_series(frames):
    """{label-tuple-string: last value} for multi-series instant results."""
    out = {}
    for fr in frames or []:
        fields = fr.get("schema", {}).get("fields", [])
        values = fr.get("data", {}).get("values", [])
        for f, col in zip(fields, values):
            if f.get("type") == "time" or f.get("name") in ("Time", "time"):
                continue
            vals = [v for v in (col or []) if isinstance(v, (int, float)) and v == v]
            if vals:
                key = ",".join(f"{k}={v}" for k, v in sorted((f.get("labels") or {}).items()))
                out[key] = float(vals[-1])
    return out
