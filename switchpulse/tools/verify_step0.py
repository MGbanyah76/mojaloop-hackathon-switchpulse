#!/usr/bin/env python3
"""Challenge 3, step 0: read-only checks against the live sandbox (through Grafana).

Prints the facts the service-impact map must be built from: deployments, StatefulSets,
pod readiness, restarts, Istio request metrics and Loki labels. It only reads data
(GET and /api/ds/query); it never writes anything to Grafana or Kubernetes.

  python tools/verify_step0.py --env-file .env.sandbox > evidence/step0-verify.txt

Credentials come from the env file / environment (GRAFANA_URL plus GRAFANA_TOKEN or
GRAFANA_USER/GRAFANA_PASSWORD), exactly as the other commands read them.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pulse.config import load_env_file  # noqa: E402
from pulse.grafana import Grafana, GrafanaError, frame_series  # noqa: E402

PROM_UID = "3bf3714b-080d-41f7-9420-a94167b41236"
LOKI_UID = "f3441de4-7e0b-4f52-86ed-72aea6d45577"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-file", default=".env.sandbox")
    ap.add_argument("--prom-uid", default=PROM_UID)
    ap.add_argument("--loki-uid", default=LOKI_UID)
    ap.add_argument("--namespace", default="mojaloop")
    a = ap.parse_args(argv)
    load_env_file(a.env_file)
    gf = Grafana()
    prom = {"type": "prometheus", "uid": a.prom_uid}
    ns = a.namespace

    def instant(expr):
        try:
            res = gf.query([{"refId": "A", "datasource": prom, "expr": expr, "instant": True, "range": False}])
            return frame_series(res.get("A"))
        except GrafanaError as e:
            return {"ERROR": str(e)}

    def section(title):
        print(f"\n=== {title} ===")

    def dump(title, expr):
        section(title)
        print(f"# {expr}")
        rows = instant(expr)
        if not rows:
            print("(no series)")
        for k, v in sorted(rows.items()):
            print(f"{v:g}\t{k}" if isinstance(v, float) else f"{v}\t{k}")
        return rows

    # 1. Deployments in every namespace (spec and available side by side)
    dump("1a. Deployments per namespace (count)", "count by (namespace) (kube_deployment_spec_replicas)")
    dump(f"1b. Deployments in {ns}: spec replicas",
         f'max by (namespace, deployment) (kube_deployment_spec_replicas{{namespace="{ns}"}})')
    dump(f"1c. Deployments in {ns}: available replicas",
         f'max by (namespace, deployment) (kube_deployment_status_replicas_available{{namespace="{ns}"}})')
    dump("1d. StatefulSets (all namespaces): spec replicas",
         "max by (namespace, statefulset) (kube_statefulset_replicas)")
    dump("1e. StatefulSets (all namespaces): ready replicas",
         "max by (namespace, statefulset) (kube_statefulset_status_replicas_ready)")
    dump("1f. Deployments outside the mojaloop namespace (spec)",
         f'max by (namespace, deployment) (kube_deployment_spec_replicas{{namespace!="{ns}"}})')

    # 2. Position handler: 0/0 deployment vs a batch variant
    dump("2. Position handler deployments",
         f'max by (deployment) (kube_deployment_status_replicas_available{{namespace="{ns}", deployment=~".*position.*"}})')

    # 3. Istio / Envoy metrics
    section("3a. istio_* metric names")
    try:
        names = sorted(n for n in gf.prom_names(a.prom_uid) if n.startswith(("istio_", "envoy_cluster_upstream_rq")))
        print("\n".join(names) or "(none)")
    except GrafanaError as e:
        print(f"ERROR {e}")
    dump("3b. istio_requests_total by destination workload (rate 5m)",
         "sum by (destination_workload_namespace, destination_workload) (rate(istio_requests_total[5m]))")
    dump("3c. istio_requests_total by response_code (rate 5m)",
         "sum by (response_code) (rate(istio_requests_total[5m]))")
    dump("3d. istio_request_duration_milliseconds_bucket series per destination workload",
         "count by (destination_workload) (istio_request_duration_milliseconds_bucket)")
    dump(f"3e. up in {ns} (what is scraped)", f'up{{namespace="{ns}"}}')

    # 4. Pod readiness and restarts
    dump(f"4a. kube_pod_status_ready{{condition=\"true\"}} in {ns}",
         f'sum by (pod) (kube_pod_status_ready{{namespace="{ns}", condition="true"}})')
    dump(f"4b. kube_pod_container_status_ready in {ns} (per pod)",
         f'min by (pod) (kube_pod_container_status_ready{{namespace="{ns}"}})')
    dump(f"4c. Restarts in the last 10 minutes in {ns}",
         f'sum by (pod) (increase(kube_pod_container_status_restarts_total{{namespace="{ns}"}}[10m])) > 0')
    dump(f"4d. Pod-to-deployment link available? (kube_pod_owner in {ns}, ReplicaSet owners)",
         f'count by (owner_kind) (kube_pod_owner{{namespace="{ns}"}})')
    dump(f"4e. ReplicaSet-to-deployment link (kube_replicaset_owner in {ns})",
         f'count by (owner_kind) (kube_replicaset_owner{{namespace="{ns}"}})')

    # 5. Loki labels
    section("5a. Loki label names")
    for path in (f"/api/datasources/uid/{a.loki_uid}/resources/labels",):
        try:
            print(gf.get(path).json().get("data"))
        except GrafanaError as e:
            print(f"ERROR {e}")
    for label in ("namespace", "app", "service_name", "container"):
        section(f"5b. Loki values of label '{label}'")
        try:
            print(gf.get(f"/api/datasources/uid/{a.loki_uid}/resources/label/{label}/values").json().get("data"))
        except GrafanaError as e:
            print(f"ERROR {e}")
    section(f"5c. Loki error lines per app, last 5 minutes (namespace={ns})")
    expr = f'sum by (app) (count_over_time({{namespace="{ns}"}} |~ "(?i)error" [5m]))'
    print(f"# {expr}")
    try:
        res = gf.query([{"refId": "L", "datasource": {"type": "loki", "uid": a.loki_uid},
                         "expr": expr, "queryType": "instant"}])
        rows = frame_series(res.get("L"))
        for k, v in sorted(rows.items()):
            print(f"{v:g}\t{k}")
        if not rows:
            print("(no series)")
    except GrafanaError as e:
        print(f"ERROR {e}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GrafanaError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(2)
