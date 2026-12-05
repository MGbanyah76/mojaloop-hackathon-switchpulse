"""SwitchPulse commands: check, baseline, render, deploy, incident."""
import datetime as dt
import json
import logging
import os
import re
import time
from math import isclose
from urllib.parse import quote

import requests
import yaml

from .grafana import Grafana, GrafanaError, frame_rows, frame_scalar, frame_series
from .queries import Prom, Sql
from .render import Renderer

log = logging.getLogger("switchpulse")
UTC = dt.timezone.utc
TOP_BUCKET_SECONDS = 5.0   # largest finite bucket of Mojaloop's default histograms


def _utc(ts):
    return dt.datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%d %H:%M:%S")


def _pct(v):
    return "n/a (no finished transfers)" if v is None else f"{float(v):.1f}%"


def _parse_time(text):
    t = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=UTC)
    return t.timestamp()


def _api_items(body, key):
    if isinstance(body, list):
        return body
    if not isinstance(body, dict):
        return [body]
    value = body.get(key)
    if value is None and isinstance(body.get("data"), (list, dict)):
        return _api_items(body["data"], key)
    if value is None:
        return [body]
    return value if isinstance(value, list) else [value]


def _admin_api_snapshot(url, token, participant_names=None):
    session = requests.Session()
    headers = {"Authorization": f"Bearer {token}"} if token else {}

    def get(path):
        response = session.get(f"{url.rstrip('/')}{path}", headers=headers, timeout=5)
        response.raise_for_status()
        return response.json()

    if participant_names:
        names = participant_names
    else:
        names = [p["name"] for p in _api_items(get("/participants"), "participants")
                 if p.get("name") and p.get("isActive", 1) and p["name"].lower() != "hub"]
    snapshot = {}
    for name in names:
        encoded = quote(name, safe="")
        values = {}
        for item in _api_items(get(f"/participants/{encoded}/positions"), "positions"):
            if item.get("currency") and item.get("value") is not None:
                values.setdefault(item["currency"], {})["position_value"] = float(item["value"])
        for account in _api_items(get(f"/participants/{encoded}/accounts"), "accounts"):
            currency = account.get("currency")
            value = account.get("value")
            if not currency or value is None:
                continue
            currency_values = values.setdefault(currency, {})
            if account.get("ledgerAccountType") == "POSITION":
                currency_values["position_value"] = float(value)
                currency_values["reserved_value"] = float(account.get("reservedValue") or 0)
            elif account.get("ledgerAccountType") == "SETTLEMENT":
                currency_values["settlement_value"] = float(value)
        for item in _api_items(get(f"/participants/{encoded}/limits"), "limits"):
            limit = item.get("limit", {})
            if limit.get("type") == "NET_DEBIT_CAP" and item.get("currency") and limit.get("value") is not None:
                values.setdefault(item["currency"], {})["ndc"] = float(limit["value"])
        snapshot[name] = values
    return snapshot


def _participant_snapshot_differences(ledger_rows, api_snapshot):
    fields = {
        "position_value": "position",
        "reserved_value": "reserved",
        "ndc": "ndc",
        "settlement_value": "settlement",
    }
    differences = []
    ledger_by_key = {(row.get("participant"), row.get("currency")): row for row in ledger_rows}
    pairs = set(ledger_by_key)
    pairs.update((participant, currency) for participant, currencies in api_snapshot.items()
                 for currency in currencies)
    for participant, currency in sorted(pairs):
        row = ledger_by_key.get((participant, currency))
        api_values = api_snapshot.get(participant, {}).get(currency)
        if row is None or api_values is None:
            missing = "ledger" if row is None else "admin_api"
            differences.append(f"{participant}/{currency} missing from {missing}")
            continue
        ledger_values = {
            "position_value": row.get("position_value"),
            "reserved_value": row.get("reserved_value"),
            "ndc": row.get("ndc"),
            "settlement_value": None if row.get("liquidity_cover") is None else -float(row["liquidity_cover"]),
        }
        for key, label in fields.items():
            left, right = ledger_values[key], api_values.get(key)
            if left is None and right is None:
                continue
            if left is None or right is None or not isclose(float(left), float(right), rel_tol=1e-6, abs_tol=0.01):
                differences.append(f"{participant}/{currency} {label}: ledger={left}, admin_api={right}")
    return differences


# ======================================================================= check
def check(cfg, gf, out=print):
    """Verify Grafana access, data sources, metric names, ledger tables and clock.
    Returns the number of problems found."""
    problems = 0

    def ok(msg):
        out(f"  [ok]   {msg}")

    def bad(msg):
        nonlocal problems
        problems += 1
        out(f"  [FAIL] {msg}")

    def warn(msg):
        out(f"  [warn] {msg}")

    out(f"Grafana {gf.url}")
    try:
        h = gf.health()
        ok(f"reachable, version {h.get('version', '?')}, database {h.get('database', '?')}")
        gf.can_auth()
        ok("token accepted")
    except GrafanaError as e:
        bad(str(e))
        return problems

    out("\nData sources")
    try:
        dss = gf.datasources()
    except GrafanaError as e:
        bad(f"cannot list data sources ({e}); the token may need the Editor role")
        dss = []
    for d in dss:
        if d.get("type") in ("prometheus", "mysql"):
            out(f"         {d['type']:<10} uid={d['uid']:<24} name={d['name']}")
    g = cfg["grafana"]
    uids = {d["uid"]: d for d in dss}
    for key, typ in (("prometheus_uid", "prometheus"), ("mysql_uid", "mysql")):
        u = g.get(key)
        if not u or u == "CHANGE_ME":
            bad(f"grafana.{key} is not set in config; copy the uid of the {typ} data source above")
        elif dss and u not in uids:
            bad(f"grafana.{key}={u} does not exist on this Grafana")
        elif dss and uids[u]["type"] != typ:
            bad(f"grafana.{key}={u} is a {uids[u]['type']} data source, expected {typ}")
        else:
            ok(f"{key} = {u}")
    if problems:
        return problems

    prom_ds = {"type": "prometheus", "uid": g["prometheus_uid"]}
    sql_ds = {"type": "mysql", "uid": g["mysql_uid"]}

    metric_names = set()
    out("\nPrometheus metrics (names in config/switchpulse.yaml -> metrics)")
    try:
        names = gf.prom_names(g["prometheus_uid"])
        metric_names = names
        ok(f"{len(names)} metric names on this Prometheus")
        moja = sorted(n for n in names if n.startswith("moja"))
        for m in Prom(cfg["metrics"]).all_metric_names():
            if f"{m}_count" in names:
                ok(f"{m}")
            else:
                stem = re.sub(r"^moja_(ml_|cl_|qs_|als_)?", "", m)
                cands = sorted({n[:-6] for n in moja if n.endswith("_count") and n[:-6].endswith(stem)})
                bad(f"{m} not found" + (f"; candidates: {', '.join(cands)}" if cands else "; no similar metric"))
        if f"{cfg['metrics']['transfer_e2e']}_bucket" not in names and f"{cfg['metrics']['transfer_e2e']}_count" in names:
            bad(f"{cfg['metrics']['transfer_e2e']} has no _bucket series: percentiles cannot be computed")
    except GrafanaError as e:
        bad(f"cannot list metric names: {e}")
    pw = cfg["participant_watch"]
    admin_url = os.environ.get(pw["admin_api_url"], "").rstrip("/")
    if pw["source"] == "admin_api":
        required = ("hub_admin_api_up", "hub_participant_position", "hub_participant_reserved",
                    "hub_participant_ndc", "hub_participant_settlement", "hub_participant_headroom",
                    "hub_participant_utilisation_pct", "hub_participant_minutes_to_limit")
        missing = [metric for metric in required if metric not in metric_names]
        if missing:
            bad(f"admin_api exporter metrics missing: {', '.join(missing)}")
        else:
            try:
                health = gf.query([{"refId": "H", "datasource": prom_ds, "instant": True, "range": False,
                                    "expr": "hub_admin_api_up"}])
                values = frame_series(health.get("H"))
                if not values:
                    bad("hub_admin_api_up has no sample")
                elif not any(value == 1 for value in values.values()):
                    bad("hub-exporter is scraped but its admin API poll is failing (hub_admin_api_up=0)")
                else:
                    ok("hub-exporter admin API poll is healthy")
            except GrafanaError as e:
                bad(f"cannot query hub-exporter health: {e}")
        if not admin_url:
            bad(f"{pw['admin_api_url']} is required when participant_watch.source is admin_api")

    out("\nCentral ledger database")
    try:
        res = gf.query([{"refId": "T", "datasource": sql_ds, "rawSql": Sql.tables_present(), "format": "table"},
                        {"refId": "K", "datasource": sql_ds, "rawSql": Sql.clock_check(), "format": "table"}])
        present = {r.get("table_name") or r.get("TABLE_NAME") for r in frame_rows(res.get("T"))}
        missing = [t for t in Sql.REQUIRED_TABLES if t not in present]
        if missing:
            bad(f"missing tables: {', '.join(missing)} (is the data source pointed at central_ledger?)")
        else:
            ok("all required tables present")
        rows = frame_rows(res.get("K"))
        if rows:
            r = rows[0]
            now_ms, utc_ms, last = r.get("db_now"), r.get("db_utc"), r.get("last_state_change")
            if isinstance(now_ms, (int, float)) and isinstance(utc_ms, (int, float)):
                off_h = (now_ms - utc_ms) / 3_600_000
                if abs(off_h) > 0.02:
                    warn(f"database clock is UTC{off_h:+.1f} h. Dashboard SQL time filters assume UTC; "
                         "ask the facilitators or set the MySQL data source time zone accordingly")
                else:
                    ok("database clock is UTC")
            if isinstance(last, (int, float)):
                age = time.time() - last / 1000
                (ok if age < 600 else warn)(f"last transfer state change {age / 60:.1f} min ago")
            else:
                warn("no transfer state changes found yet")
    except GrafanaError as e:
        bad(f"cannot query the central ledger: {e}")

    if admin_url:
        out("\nRead-only admin API / ledger cross-check")
        try:
            api_snapshot = _admin_api_snapshot(
                admin_url, os.environ.get("SWITCHPULSE_ADMIN_API_TOKEN"),
                pw["participants"] or None)
            liquidity = gf.query([{"refId": "P", "datasource": sql_ds,
                                   "rawSql": Sql.participant_liquidity(
                                       participants=pw["participants"], currencies=pw["currencies"]),
                                   "format": "table"}])
            rows = frame_rows(liquidity.get("P"))
            if not rows:
                raise ValueError("ledger returned no participant rows")
            differences = _participant_snapshot_differences(rows, api_snapshot)
            if differences:
                (bad if pw["source"] == "admin_api" else warn)(
                    f"{len(differences)} participant value(s) differ between sources")
                for difference in differences[:20]:
                    out(f"         {difference}")
            else:
                ok(f"participant positions, reserved amounts, NDC and settlement balances agree "
                   f"for {len(rows)} ledger rows")
        except (GrafanaError, requests.RequestException, ValueError, KeyError) as e:
            message = f"cross-source comparison unavailable ({type(e).__name__})"
            (bad if pw["source"] == "admin_api" else warn)(message)

    out("\nTraffic in the last 10 minutes")
    try:
        sql = Sql(cfg["states"])
        res = gf.query([{"refId": "F", "datasource": sql_ds, "format": "table",
                         "rawSql": sql.failure_summary(Sql.window(10))},
                        {"refId": "S", "datasource": prom_ds, "instant": True, "range": False,
                         "expr": Prom(cfg["metrics"]).samples("10m")}])
        r = (frame_rows(res.get("F")) or [{}])[0]
        out(f"         ledger: completed={r.get('completed')} failed={r.get('failed')} failure%={r.get('failure_pct')}")
        s = frame_scalar(res.get("S"))
        out(f"         prometheus: successful transfer timings={s}")
        if not r.get("completed") and not s:
            warn("no traffic: start the load generator before taking a baseline")
    except GrafanaError as e:
        bad(f"traffic query failed: {e}")
    return problems


# ==================================================================== baseline
def baseline(cfg, gf, end=None, start=None, force=False, out=print):
    b = cfg["baseline"]
    end = end or time.time()
    start = start or end - 60 * int(b["observation_minutes"])
    if end <= start:
        raise ValueError("baseline end must be after start")
    mins = max(1, int(round((end - start) / 60)))
    win = f"{mins}m"
    g = cfg["grafana"]
    prom_ds = {"type": "prometheus", "uid": g["prometheus_uid"]}
    sql_ds = {"type": "mysql", "uid": g["mysql_uid"]}
    prom, sql = Prom(cfg["metrics"]), Sql(cfg["states"])
    q = float(cfg["latency"]["quantile"])

    def pq(ref, expr):
        return {"refId": ref, "datasource": prom_ds, "expr": expr, "instant": True, "range": False}

    queries = [pq("P95", prom.quantile_over(q, win)), pq("P50", prom.quantile_over(0.5, win)),
               pq("N", prom.samples(win)), pq("CB", prom.callback_avg_over(win)),
               pq("CBD", prom.callback_avg_over(win, by_dest=True)),
               pq("CBF", prom.callback_failure_pct(
                   win, cfg["participant_watch"]["responsiveness"]["callback_min_attempts"])),
               pq("PWR", f"deriv(hub_participant_position[{win}]) * 60")]
    queries += [pq(f"PH_{p}", prom.phase_avg_over(p, win)) for p in cfg["metrics"]["phases"]]
    res = gf.query(queries, start=end - 60, end=end)
    led = gf.query([{"refId": "L", "datasource": sql_ds, "format": "table",
                     "rawSql": sql.failure_summary("$__timeFilter(tsc.createdDate)")}], start=start, end=end)
    pwled = gf.query([{"refId": "PW", "datasource": sql_ds, "format": "table",
                       "rawSql": sql.participant_liquidity()}], start=start, end=end)
    pwstuck = gf.query([{"refId": "PWS", "datasource": sql_ds, "format": "table",
                         "rawSql": sql.participant_stuck(
                             Sql.window(cfg["participant_watch"]["responsiveness"]["window_minutes"]),
                             cfg["participant_watch"]["responsiveness"]["stuck_reserved_seconds"])}],
                       start=start, end=end)
    r = (frame_rows(led.get("L")) or [{}])[0]
    completed, failed = int(r.get("completed") or 0), int(r.get("failed") or 0)
    finished = completed + failed
    values = {
        "finished_transfers": finished, "completed_transfers": completed, "failed_transfers": failed,
        "failure_pct": None if finished == 0 else round(100.0 * failed / finished, 4),
        "latency_samples": frame_scalar(res.get("N")),
        "p95_seconds": frame_scalar(res.get("P95")),   # the configured quantile (default p95)
        "p50_seconds": frame_scalar(res.get("P50")),
        "callback_avg_seconds": frame_scalar(res.get("CB")),
        "callback_avg_seconds_by_dfsp": {k.replace("dest=", ""): round(v, 6) for k, v in frame_series(res.get("CBD")).items()},
        "phase_avg_seconds": {p: frame_scalar(res.get(f"PH_{p}")) for p in cfg["metrics"]["phases"]},
    }
    participant_baselines = {}
    callback_times = {k.replace("dest=", ""): v for k, v in frame_series(res.get("CBD")).items()}
    callback_failures = {k.replace("dest=", ""): v for k, v in frame_series(res.get("CBF")).items()}
    position_rates = frame_series(res.get("PWR"))
    stuck_counts = {r["payee"]: int(r.get("stuck_transfers") or 0)
                    for r in frame_rows(pwstuck.get("PWS")) if r.get("payee")}
    for row in frame_rows(pwled.get("PW")):
        participant = row.get("participant")
        if participant:
            values_for_participant = {
                "normal_utilisation_pct": row.get("utilisation_pct"),
                "normal_stuck_count": stuck_counts.get(participant, 0),
            }
            if participant in callback_times:
                values_for_participant["normal_callback_response_seconds"] = callback_times[participant]
            if participant in callback_failures:
                values_for_participant["normal_callback_failure_pct"] = callback_failures[participant]
            for label_set, rate in position_rates.items():
                labels = dict(item.split("=", 1) for item in label_set.split(",") if "=" in item)
                if labels.get("participant") == participant and labels.get("currency") == row.get("currency"):
                    values_for_participant["position_change_rate_per_minute"] = rate
                    break
            participant_baselines.setdefault(participant, {})[row.get("currency") or ""] = values_for_participant
    values["participant_watch"] = participant_baselines
    problems = []
    if finished < int(b["min_completed_transfers"]):
        problems.append(f"only {finished} finished transfers in the window (need {b['min_completed_transfers']})")
    if not values["latency_samples"]:
        problems.append("no latency samples from Prometheus (check metric names with `check`)")
    if values["p95_seconds"] is None:
        problems.append("p95 could not be computed")
    elif values["p95_seconds"] >= TOP_BUCKET_SECONDS * 0.99:
        problems.append("p95 is at the top histogram bucket (5 s): the baseline is not reliable")
    for p in problems:
        out(f"  [problem] {p}")
    if problems and not force:
        raise ValueError("baseline not saved; fix the problems above or re-run with --force")
    doc = {
        "captured_at_utc": _utc(time.time()),
        "window": {"start_utc": _utc(start), "end_utc": _utc(end), "minutes": mins},
        "source": {"grafana": gf.url, "prometheus_uid": g["prometheus_uid"], "mysql_uid": g["mysql_uid"]},
        "forced": bool(problems),
        "values": values,
        "notes": "Measured from real sandbox traffic over the window above. "
                 "Latency percentiles are interpolated from Mojaloop histogram buckets (0.01-5 s).",
    }
    path = cfg.path(b["file"])
    with open(path, "w") as f:
        f.write("# Written by `switchpulse.py baseline`. Re-run to replace; do not edit by hand.\n")
        yaml.safe_dump(doc, f, sort_keys=False)
    out(f"Baseline saved to {path}")
    out(f"  finished={finished} failure%={values['failure_pct']} p95={values['p95_seconds']} p50={values['p50_seconds']}")
    return doc


# ====================================================================== deploy
def _contact_settings(cp):
    out = {}
    for k, v in cp["settings"].items():
        m = re.fullmatch(r"\$\{(\w+)\}", str(v))
        if m:
            val = os.environ.get(m.group(1))
            if not val:
                raise ValueError(f"environment variable {m.group(1)} is not set (needed by the contact point)")
            out[k] = val
        else:
            out[k] = v
    return dict(cp, settings=out)


def deploy(cfg, gf, dry_run=False, out=print):
    if not cfg.datasource_uids_set():
        raise ValueError("set grafana.prometheus_uid and grafana.mysql_uid first (see `switchpulse.py check`)")
    r = Renderer(cfg, gf.url)
    dash, rules, cp = r.dashboard(), r.rules(), r.contact_point()
    cp = _contact_settings(cp)
    folder_title = f"{cfg['grafana']['folder']} ({cfg.team})"
    out(f"Target {gf.url}  folder '{folder_title}'  dashboard {dash['uid']}  {len(rules)} rules")
    if dry_run:
        out("dry run: nothing changed")
        return
    out(f"  folder: {gf.ensure_folder(cfg.folder_uid, folder_title)}")
    out(f"  contact point '{cp['name']}': {gf.upsert_contact_point(cp)}")
    res = gf.put_dashboard(dash, cfg.folder_uid, f"switchpulse deploy {_utc(time.time())}")
    out(f"  dashboard: {res.get('status', 'ok')} {gf.url}{res.get('url', '')}")
    wanted = {x["uid"] for x in rules}
    for rule in rules:
        out(f"  rule {rule['uid']}: {gf.upsert_rule(rule)}")
    existing = gf.get("/api/v1/provisioning/alert-rules").json()
    for e in existing:
        if e.get("ruleGroup") == cfg.rule_group and e.get("folderUID") == cfg.folder_uid and e["uid"] not in wanted:
            gf.delete_rule(e["uid"])
            out(f"  rule {e['uid']}: removed (no longer generated)")
    gf.set_group_interval(cfg.folder_uid, cfg.rule_group, 30)
    out("  rule group evaluation interval: 30s")
    out("Done. Notification policies were not changed: rules route straight to the contact point.")


# ==================================================================== incident
def incident(cfg, gf, minutes=15, participant=None, out=print):
    """Ticket text listing the affected scope over the last N minutes."""
    sql_ds = {"type": "mysql", "uid": cfg["grafana"]["mysql_uid"]}
    sql = Sql(cfg["states"])
    w = Sql.window(minutes)
    res = gf.query([
        {"refId": "S", "datasource": sql_ds, "format": "table", "rawSql": sql.failure_summary(w)},
        {"refId": "C", "datasource": sql_ds, "format": "table", "rawSql": sql.failure_by_corridor(w)},
        {"refId": "E", "datasource": sql_ds, "format": "table", "rawSql": sql.failures_by_error(w)},
        {"refId": "T", "datasource": sql_ds, "format": "table",
         "rawSql": sql.affected_transfers(w, participant_filter=participant, limit=50)},
        {"refId": "PW", "datasource": sql_ds, "format": "table",
         "rawSql": sql.participant_affected_transfers(w, participant, 100)},
        {"refId": "D", "datasource": sql_ds, "format": "table",
         "rawSql": sql.durations_by_corridor(w, cfg["latency"]["slow_transfer_seconds"])}])
    s = (frame_rows(res.get("S")) or [{}])[0]
    lines = [f"# SwitchPulse incident summary — last {minutes} min (generated {_utc(time.time())} UTC)", "",
             f"Completed {s.get('completed')}, failed {s.get('failed')}, failure rate {_pct(s.get('failure_pct'))} "
             f"(threshold {cfg.failure_threshold():.1f}%)", "", "## Corridors", "",
             "| payer | payee | completed | failed | failure % |", "|---|---|---|---|---|"]
    for r in frame_rows(res.get("C")):
        lines.append(f"| {r.get('payer')} | {r.get('payee')} | {r.get('completed')} | {r.get('failed')} | {_pct(r.get('failure_pct'))} |")
    lines += ["", "## Error codes", "", "| code | description | transfers |", "|---|---|---|"]
    for r in frame_rows(res.get("E")):
        lines.append(f"| {r.get('error_code')} | {r.get('description')} | {r.get('transfers')} |")
    lines += ["", "## Slowest corridors (ledger, whole seconds)", "",
              "| payer | payee | transfers | avg s | max s | slow |", "|---|---|---|---|---|---|"]
    for r in frame_rows(res.get("D")):
        lines.append(f"| {r.get('payer')} | {r.get('payee')} | {r.get('transfers')} | {r.get('avg_seconds')} | "
                     f"{r.get('max_seconds')} | {r.get('slow_transfers')} |")
    lines += ["", "## Affected transfers (latest 50 failed)", "",
              "| transfer id | payer | payee | amount | state | error |", "|---|---|---|---|---|---|"]
    for r in frame_rows(res.get("T")):
        lines.append(f"| {r.get('transfer_id')} | {r.get('payer')} | {r.get('payee')} | {r.get('amount')} {r.get('currency')} "
                     f"| {r.get('state')} | {r.get('error_code')} {r.get('reason') or ''} |")
    if participant:
        lines += ["", f"## Participant Watch — DFSP: {participant}", "",
                  "| transfer id | role | amount | state | error | age s |", "|---|---|---|---|---|---|"]
        for r in frame_rows(res.get("PW")):
            lines.append(f"| {r.get('transfer_id')} | {r.get('role')} | {r.get('amount')} {r.get('currency')} "
                         f"| {r.get('state')} | {r.get('error_code') or r.get('error') or ''} | {r.get('age_seconds') or ''} |")
    text = "\n".join(lines) + "\n"
    out(text)
    return text
