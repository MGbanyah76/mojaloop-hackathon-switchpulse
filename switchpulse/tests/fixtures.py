"""
Test fixtures. EVERYTHING HERE IS SIMULATED TEST DATA, used only by the test suite.

- LedgerDB: SQLite database with the central-ledger tables SwitchPulse reads
  (columns copied from central-ledger migrations 200100, 300200, 300400,
  310100, 310200, 110600 and 910100). SwitchPulse's MySQL queries are translated
  to SQLite with sqlglot, so this tests the query LOGIC, not MySQL itself.
- MockGrafana: a local HTTP server implementing the Grafana API calls SwitchPulse
  makes. /api/ds/query runs SQL against LedgerDB and answers PromQL with canned values.
- MockSDK: a payer SDK scheme adapter outbound API.
"""
import datetime as dt
import json
import re
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import sqlglot

NOW = dt.datetime(2026, 12, 7, 12, 0, 0)

SCHEMA = """
CREATE TABLE participant (participantId INTEGER PRIMARY KEY, name TEXT, description TEXT,
  isActive INTEGER DEFAULT 1, createdDate TEXT, createdBy TEXT);
CREATE TABLE participantCurrency (participantCurrencyId INTEGER PRIMARY KEY, participantId INTEGER,
  currencyId TEXT, ledgerAccountTypeId INTEGER, isActive INTEGER, createdDate TEXT, createdBy TEXT);
CREATE TABLE transferParticipantRoleType (transferParticipantRoleTypeId INTEGER PRIMARY KEY, name TEXT,
  description TEXT, isActive INTEGER, createdDate TEXT);
CREATE TABLE transfer (transferId TEXT PRIMARY KEY, amount NUMERIC, currencyId TEXT, ilpCondition TEXT,
  expirationDate TEXT, createdDate TEXT);
CREATE TABLE transferParticipant (transferParticipantId INTEGER PRIMARY KEY AUTOINCREMENT, transferId TEXT,
  participantCurrencyId INTEGER, transferParticipantRoleTypeId INTEGER, ledgerEntryTypeId INTEGER,
  amount NUMERIC, createdDate TEXT);
CREATE TABLE transferStateChange (transferStateChangeId INTEGER PRIMARY KEY AUTOINCREMENT, transferId TEXT,
  transferStateId TEXT, reason TEXT, createdDate TEXT);
CREATE TABLE transferError (transferId TEXT PRIMARY KEY, transferStateChangeId INTEGER, errorCode INTEGER,
  errorDescription TEXT, createdDate TEXT);
CREATE TABLE ledgerAccountType (ledgerAccountTypeId INTEGER PRIMARY KEY, name TEXT, isActive INTEGER);
CREATE TABLE participantPosition (participantCurrencyId INTEGER PRIMARY KEY, value NUMERIC,
  reservedValue NUMERIC, changedDate TEXT);
CREATE TABLE participantLimitType (participantLimitTypeId INTEGER PRIMARY KEY, name TEXT, isActive INTEGER);
CREATE TABLE participantLimit (participantLimitId INTEGER PRIMARY KEY, participantCurrencyId INTEGER,
  participantLimitTypeId INTEGER, value NUMERIC, thresholdAlarmPercentage NUMERIC,
  startAfterParticipantPositionChangeId INTEGER, isActive INTEGER, createdDate TEXT, createdBy TEXT);
INSERT INTO transferParticipantRoleType VALUES
  (1,'PAYER_DFSP','',1,''),(2,'PAYEE_DFSP','',1,''),(3,'HUB','',1,''),(4,'DFSP_SETTLEMENT','',1,''),(5,'DFSP_POSITION','',1,'');
INSERT INTO ledgerAccountType VALUES (1,'POSITION',1),(2,'SETTLEMENT',1);
INSERT INTO participantLimitType VALUES (1,'NET_DEBIT_CAP',1);
"""


def ts(t):
    return t.strftime("%Y-%m-%d %H:%M:%S")


class LedgerDB:
    def __init__(self, now=NOW):
        self.now = now
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.create_function("NOW", 0, lambda: ts(self.now))
        self.db.create_function("UTC_TIMESTAMP", 0, lambda: ts(self.now))
        self.db.create_function("DATABASE", 0, lambda: "central_ledger")
        self.db.create_function("regexp", 2, lambda p, v: v is not None and re.search(p, v) is not None)
        self.db.create_function("TIMESTAMPDIFF", 3, self._tsdiff)
        self._pid = {}
        self.lock = threading.Lock()

    @staticmethod
    def _tsdiff(end, start, unit):
        f = "%Y-%m-%d %H:%M:%S"
        return int((dt.datetime.strptime(end, f) - dt.datetime.strptime(start, f)).total_seconds())

    def _participant(self, name):
        if name not in self._pid:
            pid = len(self._pid) + 1
            self.db.execute("INSERT INTO participant VALUES (?,?,?,1,?,?)", (pid, name, "", ts(self.now), "test"))
            self._pid[name] = pid
            self.db.execute("INSERT INTO participantCurrency VALUES (?,?,?,?,1,?,?)",
                            (pid, pid, "USD", 1, ts(self.now), "test"))
            settlement_pc = pid + 100000
            self.db.execute("INSERT INTO participantCurrency VALUES (?,?,?,?,1,?,?)",
                            (settlement_pc, pid, "USD", 2, ts(self.now), "test"))
        return self._pid[name]

    def set_participant_liquidity(self, name, position=0, reserved=0, ndc=None,
                                  settlement_value=0):
        pid = self._participant(name)
        position_pc = pid
        settlement_pc = pid + 100000
        self.db.execute("DELETE FROM participantPosition WHERE participantCurrencyId IN (?,?)",
                        (position_pc, settlement_pc))
        self.db.execute("INSERT INTO participantPosition VALUES (?,?,?,?)",
                        (position_pc, position, reserved, ts(self.now)))
        self.db.execute("INSERT INTO participantPosition VALUES (?,?,?,?)",
                        (settlement_pc, settlement_value, 0, ts(self.now)))
        self.db.execute("DELETE FROM participantLimit WHERE participantCurrencyId=?", (position_pc,))
        if ndc is not None:
            limit_id = position_pc
            self.db.execute("INSERT INTO participantLimit VALUES (?,?,?,?,?,?,?,?,?)",
                            (limit_id, position_pc, 1, ndc, 75, 0, 1, ts(self.now), "test"))

    def _state(self, tid, state, at, reason=None):
        cur = self.db.execute("INSERT INTO transferStateChange (transferId, transferStateId, reason, createdDate) "
                              "VALUES (?,?,?,?)", (tid, state, reason, ts(at)))
        return cur.lastrowid

    def add(self, tid, payer, payee, start, outcome, secs=1, amount=10, error=None, duplicate_final=False):
        """outcome: committed | rejected | error | expired | inflight"""
        end = start + dt.timedelta(seconds=secs)
        self.db.execute("INSERT INTO transfer VALUES (?,?,?,?,?,?)", (tid, amount, "USD", "c", ts(end), ts(start)))
        for role, name in ((1, payer), (2, payee)):
            self.db.execute("INSERT INTO transferParticipant (transferId, participantCurrencyId, "
                            "transferParticipantRoleTypeId, ledgerEntryTypeId, amount, createdDate) VALUES (?,?,?,?,?,?)",
                            (tid, self._participant(name), role, 1, amount, ts(start)))
        self._state(tid, "RECEIVED_PREPARE", start)
        self._state(tid, "RESERVED", start)
        final = {"committed": ("RECEIVED_FULFIL", "COMMITTED"), "rejected": ("RECEIVED_REJECT", "ABORTED_REJECTED"),
                 "error": ("RECEIVED_ERROR", "ABORTED_ERROR"), "expired": ("RESERVED_TIMEOUT", "EXPIRED_RESERVED")}
        if outcome == "inflight":
            return
        mid, last = final[outcome]
        mid_id = self._state(tid, mid, end)
        self._state(tid, last, end, reason=None if outcome == "committed" else "test")
        if duplicate_final:
            self._state(tid, last, end)
        if error:
            # As central-ledger does: one error per transfer (PK transferId),
            # linked to the intermediate state change, not the final one.
            self.db.execute("INSERT INTO transferError VALUES (?,?,?,?,?)", (tid, mid_id, error[0], error[1], ts(end)))

    # ------------------------------------------------------------- execution
    def run_mysql(self, sql, frm=None, to=None):
        """Translate a MySQL query (with Grafana macros) to SQLite and run it."""
        if frm is not None:
            sql = re.sub(r"\$__timeFilter\(([^)]+)\)", lambda m: f"{m.group(1)} BETWEEN '{ts(frm)}' AND '{ts(to)}'", sql)
        sql = re.sub(r"\$__timeGroupAlias\(([^,]+),\s*'1m'\)", r"strftime('%Y-%m-%d %H:%M:00', \1) AS time", sql)
        sql = sql.replace("information_schema.tables", "(SELECT name AS table_name, 'main' AS table_schema "
                                                        "FROM sqlite_master WHERE type='table')")
        lite = sqlglot.transpile(sql, read="mysql", write="sqlite")[0]
        lite = re.sub(r",\s*SECOND\)", ", 'SECOND')", lite)
        with self.lock:
            rows = self.db.execute(lite).fetchall()
        return [dict(r) for r in rows]


# =========================================================== mock Grafana API
class MockGrafana:
    PROM_NAMES = ["moja_ml_tx_transfer_prepare_bucket", "moja_ml_tx_transfer_prepare_count",
                  "moja_ml_tx_transfer_prepare_sum", "moja_ml_tx_transfer_fulfil_bucket",
                  "moja_ml_tx_transfer_fulfil_count", "moja_ml_tx_transfer_fulfil_sum",
                  "moja_als_ing_getPartiesByTypeAndID_count", "moja_als_ing_getPartiesByTypeAndID_sum",
                  "moja_ml_notification_event_delivery_count", "moja_ml_notification_event_delivery_sum",
                  "kube_deployment_status_replicas_available", "kube_deployment_spec_replicas",
                  "kube_statefulset_status_replicas_ready", "kube_statefulset_replicas",
                  "kube_pod_container_status_restarts_total", "kube_pod_owner", "kube_replicaset_owner",
                  "istio_requests_total",
                  "istio_request_duration_milliseconds_bucket", "up"]

    def __init__(self, ledger, prom_values=None, token="test-token"):
        self.ledger = ledger
        self.prom = dict(prom_values or {})   # copy: tests mutate it
        self.token = token
        self.calls = []
        self.folders, self.dashboards, self.contact_points, self.rules = {}, {}, {}, {}
        self.group_intervals = {}
        self.policies_touched = False
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self):
        self.srv.shutdown()

    # ------------------------------------------------------------ ds/query
    def _sql_frame(self, rows):
        if not rows:
            return [{"schema": {"fields": []}, "data": {"values": []}}]
        cols = list(rows[0].keys())
        values = []
        for c in cols:
            col = []
            for r in rows:
                v = r[c]
                if c in ("db_now", "db_utc", "last_state_change", "time") and isinstance(v, str):
                    v = int(dt.datetime.strptime(v[:19], "%Y-%m-%d %H:%M:%S").replace(
                        tzinfo=dt.timezone.utc).timestamp() * 1000)
                col.append(v)
            values.append(col)
        return [{"schema": {"fields": [{"name": c} for c in cols]}, "data": {"values": values}}]

    def _prom_frame(self, ref, expr):
        val = self.prom.get(ref)
        if val is None:
            return []
        if isinstance(val, dict):   # multi-series: {label_value: number}
            return [{"schema": {"fields": [{"name": "Time", "type": "time"},
                                           {"name": "Value", "type": "number", "labels": {"dest": k}}]},
                     "data": {"values": [[1], [v]]}} for k, v in val.items()]
        return [{"schema": {"fields": [{"name": "Time", "type": "time"}, {"name": "Value", "type": "number"}]},
                 "data": {"values": [[1], [val]]}}]

    def _ds_query(self, body):
        frm = dt.datetime.fromtimestamp(int(body["from"]) / 1000, dt.timezone.utc).replace(tzinfo=None)
        to = dt.datetime.fromtimestamp(int(body["to"]) / 1000, dt.timezone.utc).replace(tzinfo=None)
        results = {}
        for q in body["queries"]:
            ref = q["refId"]
            if "rawSql" in q:
                try:
                    results[ref] = {"frames": self._sql_frame(self.ledger.run_mysql(q["rawSql"], frm, to))}
                except Exception as e:   # surface SQL errors like Grafana does
                    results[ref] = {"error": f"{e.__class__.__name__}: {e}", "frames": []}
            else:
                results[ref] = {"frames": self._prom_frame(ref, q.get("expr", ""))}
        return {"results": results}

    # ------------------------------------------------------------- routing
    def _handler(self):
        mg = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self, code, obj):
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _body(self):
                n = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(n) or b"{}") if n else {}

            def _route(self):
                p = self.path.split("?")[0]
                mg.calls.append((self.command, p, dict(self.headers)))
                if p != "/api/health" and self.headers.get("Authorization") != f"Bearer {mg.token}":
                    return self._reply(401, {"message": "Unauthorized"})
                m, b = self.command, None
                if m in ("POST", "PUT"):
                    b = self._body()
                if p == "/api/health":
                    return self._reply(200, {"version": "11.3.0", "database": "ok"})
                if p == "/api/search":
                    return self._reply(200, [])
                if p == "/api/datasources":
                    return self._reply(200, [{"uid": "prom1", "type": "prometheus", "name": "Prometheus"},
                                             {"uid": "my1", "type": "mysql", "name": "central_ledger"}])
                if p.endswith("/api/v1/label/__name__/values"):
                    return self._reply(200, {"status": "success", "data": mg.PROM_NAMES})
                if p == "/api/ds/query":
                    return self._reply(200, mg._ds_query(b))
                if p.startswith("/api/folders"):
                    if m == "GET":
                        uid = p.rsplit("/", 1)[1]
                        return self._reply(200 if uid in mg.folders else 404, mg.folders.get(uid, {}))
                    mg.folders[b["uid"]] = b
                    return self._reply(200, b)
                if p == "/api/dashboards/db":
                    mg.dashboards[b["dashboard"]["uid"]] = b
                    return self._reply(200, {"status": "success", "url": f"/d/{b['dashboard']['uid']}"})
                if p == "/api/v1/provisioning/contact-points":
                    if m == "GET":
                        return self._reply(200, list(mg.contact_points.values()))
                    mg.contact_points[b["uid"]] = b
                    return self._reply(202, b)
                if p.startswith("/api/v1/provisioning/contact-points/"):
                    mg.contact_points[b["uid"]] = b
                    return self._reply(202, b)
                if p == "/api/v1/provisioning/alert-rules":
                    if m == "GET":
                        return self._reply(200, list(mg.rules.values()))
                    mg.rules[b["uid"]] = b
                    return self._reply(201, b)
                if p.startswith("/api/v1/provisioning/alert-rules/"):
                    uid = p.rsplit("/", 1)[1]
                    if m == "GET":
                        return self._reply(200 if uid in mg.rules else 404, mg.rules.get(uid, {}))
                    if m == "DELETE":
                        mg.rules.pop(uid, None)
                        return self._reply(204, {})
                    mg.rules[uid] = b
                    return self._reply(200, b)
                if "/rule-groups/" in p:
                    key = p.split("/folder/")[1]
                    if m == "GET":
                        return self._reply(200, {"title": key, "interval": 60, "rules": []})
                    mg.group_intervals[key] = b["interval"]
                    return self._reply(200, b)
                if "policies" in p:
                    mg.policies_touched = True
                return self._reply(404, {"message": f"not mocked: {m} {p}"})

            do_GET = do_POST = do_PUT = do_DELETE = _route

        return H


# ================================================================ mock SDK
class MockSDK:
    """Payer SDK scheme adapter outbound API. Amount 123 -> ERROR_OCCURRED (4001),
    like the mojaloop-simulator example rule. Auto-accept is OFF, so the load
    generator has to continue through party and quote acceptance."""

    def __init__(self):
        self.requests = []
        self.state = {}
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self):
        self.srv.shutdown()

    def _handler(self):
        sdk = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _reply(self, code, obj):
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                sdk.requests.append(("POST", b))
                tid = "t-" + b["homeTransactionId"]
                sdk.state[tid] = b
                self._reply(200, {"transferId": tid, "currentState": "WAITING_FOR_PARTY_ACCEPTANCE"})

            def do_PUT(self):
                b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                tid = self.path.rsplit("/", 1)[1]
                sdk.requests.append(("PUT", b))
                if b.get("acceptParty"):
                    return self._reply(200, {"transferId": tid, "currentState": "WAITING_FOR_QUOTE_ACCEPTANCE"})
                if sdk.state[tid]["amount"] == "123":
                    return self._reply(500, {"transferId": tid, "currentState": "ERROR_OCCURRED", "lastError": {
                        "httpStatusCode": 500, "mojaloopError": {"errorInformation": {
                            "errorCode": "4001", "errorDescription": "Payer FSP insufficient liquidity"}}}})
                self._reply(200, {"transferId": tid, "currentState": "COMPLETED"})

        return H
