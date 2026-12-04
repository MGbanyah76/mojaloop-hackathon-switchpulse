"""Load generator and delay proxy against local mock services."""
import csv
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

from tests.fixtures import MockSDK
from tools import delay_proxy, loadgen


def test_loadgen_completes_and_injects_failures(tmp_path):
    sdk = MockSDK()
    try:
        lg = loadgen.LoadGen(sdk.url, {"idType": "MSISDN", "idValue": "1"}, {"idType": "MSISDN", "idValue": "2"},
                             "USD", timeout=5)
        csv_path = tmp_path / "log.csv"
        res = loadgen.run(lg, rate=20, seconds=1, failure_fraction=0.25, amount="10", failure_amount="123",
                          phase="fault-A", csv_path=str(csv_path), out=lambda *_: None)
    finally:
        sdk.stop()
    assert len(res) == 20
    injected = [r for r in res if r["injected_failure"]]
    assert len(injected) == 5
    assert all(r["outcome"] == "failed" and r["error"].startswith("4001") for r in injected)
    assert all(r["outcome"] == "completed" and r["sdk_state"] == "COMPLETED" for r in res if not r["injected_failure"])
    rows = list(csv.DictReader(open(csv_path)))
    assert len(rows) == 20 and rows[0]["phase"] == "fault-A"
    puts = [b for m, b in sdk.requests if m == "PUT"]
    assert {"acceptParty": True} in puts and {"acceptQuote": True} in puts     # continued through acceptance
    posted = [b for m, b in sdk.requests if m == "POST"][0]
    assert posted["amountType"] == "SEND" and posted["transactionType"] == "TRANSFER"


def test_loadgen_enforces_rate_cap(monkeypatch, tmp_path):
    monkeypatch.setenv("SDK_OUTBOUND_URL", "http://127.0.0.1:9")
    for v in ("PAYER_ID_TYPE", "PAYER_ID_VALUE", "PAYEE_ID_TYPE", "PAYEE_ID_VALUE"):
        monkeypatch.setenv(v, "x")
    with pytest.raises(SystemExit, match="cap"):
        loadgen.main(["--phase", "x", "--rate", "10", "--env-file", str(tmp_path / "none")])


class Upstream:
    def __init__(self):
        self.seen = []
        up = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _any(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                up.seen.append((self.command, self.path, self.headers.get("FSPIOP-Source"), body))
                data = json.dumps({"ok": True, "path": self.path}).encode()
                self.send_response(201)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = _any

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


def test_delay_proxy_adds_controlled_delay():
    up = Upstream()
    st = delay_proxy.State(up.url, 0, r"^/transfers", token="secret")
    srv = delay_proxy.serve("127.0.0.1:0", st)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        t0 = time.monotonic()
        r = requests.post(f"{base}/transfers", json={"a": 1}, headers={"FSPIOP-Source": "payeefsp"})
        fast = time.monotonic() - t0
        assert r.status_code == 201 and r.json()["path"] == "/transfers"
        assert up.seen[-1][2] == "payeefsp" and json.loads(up.seen[-1][3]) == {"a": 1}   # forwarded intact
        assert requests.post(f"{base}/__switchpulse/delay?ms=400").status_code == 403    # token required
        assert requests.post(f"{base}/__switchpulse/delay?ms=99999",
                             headers={"X-Control-Token": "secret"}).status_code == 400  # bounded
        assert requests.post(f"{base}/__switchpulse/delay?ms=400",
                             headers={"X-Control-Token": "secret"}).json() == {"delay_ms": 400}
        t0 = time.monotonic()
        requests.put(f"{base}/transfers/abc", json={})
        slow = time.monotonic() - t0
        assert slow >= 0.4 and slow - fast >= 0.35
        t0 = time.monotonic()
        requests.get(f"{base}/parties/MSISDN/1")                  # other paths are not delayed
        assert time.monotonic() - t0 < 0.3
        requests.post(f"{base}/__switchpulse/delay?ms=0", headers={"X-Control-Token": "secret"})
        assert requests.get(f"{base}/__switchpulse/delay").json()["delay_ms"] == 0       # recovery
    finally:
        srv.shutdown()
        up.srv.shutdown()


def test_delay_proxy_reports_unreachable_upstream():
    st = delay_proxy.State("http://127.0.0.1:9", 0, r"^/transfers", token=None)
    srv = delay_proxy.serve("127.0.0.1:0", st)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        r = requests.post(f"http://127.0.0.1:{srv.server_address[1]}/transfers", json={})
        assert r.status_code == 502
    finally:
        srv.shutdown()
