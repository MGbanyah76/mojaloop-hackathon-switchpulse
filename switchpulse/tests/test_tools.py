"""Load generator and delay proxy against local mock services."""
import csv
import base64
import datetime as dt
import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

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


class MockPivotal:
    def __init__(self, fail=False):
        self.seen = []
        self.fail = fail
        up = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def _respond(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                body = json.loads(raw)
                up.seen.append((self.command, self.path, self.headers, raw, body))
                if up.fail:
                    status = 500
                    payload = {"errorInformation": {
                        "errorCode": "4001", "errorDescription": "must not be copied to the CSV"
                    }}
                elif self.command == "POST":
                    status = 200
                    payload = {"transferId": "mock-transfer", "currentState": "WAITING_FOR_PARTY_ACCEPTANCE"}
                elif body.get("acceptParty"):
                    status = 200
                    payload = {"transferId": "mock-transfer", "currentState": "WAITING_FOR_QUOTE_ACCEPTANCE"}
                else:
                    status = 200
                    payload = {"transferId": "mock-transfer", "currentState": "COMPLETED"}
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_POST = do_PUT = _respond

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/secured"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


def _decode_segment(segment):
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def test_pivotal_loadgen_signs_compact_body_and_completes_in_order():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    server = MockPivotal()
    lg = loadgen.PivotalLoadGen(
        server.url,
        {"fspId": "team2", "idType": "MSISDN", "idValue": "0123456789", "type": "CONSUMER"},
        {"fspId": "wallet2", "idType": "MSISDN", "idValue": "9883877143", "type": "CONSUMER"},
        "LRD", private_key, timeout=5,
    )
    try:
        result = lg.transfer("4")
    finally:
        server.stop()

    assert result[:4] == ("completed", "mock-transfer", "COMPLETED", None)
    assert [(method, path) for method, path, *_ in server.seen] == [
        ("POST", "/secured/sendmoney"),
        ("PUT", "/secured/sendmoney/mock-transfer"),
        ("PUT", "/secured/sendmoney/mock-transfer"),
    ]
    assert server.seen[0][4] == {
        "homeTransactionId": server.seen[0][4]["homeTransactionId"],
        "from": {"fspId": "team2", "idType": "MSISDN", "idValue": "0123456789", "type": "CONSUMER"},
        "to": {"fspId": "wallet2", "idType": "MSISDN", "idValue": "9883877143", "type": "CONSUMER"},
        "amountType": "RECEIVE",
        "currency": "LRD",
        "amount": "4",
        "transactionType": "TRANSFER",
        "subScenario": "PERSON_TO_PERSON",
        "note": "QA Testing",
    }
    uuid.UUID(server.seen[0][4]["homeTransactionId"])
    assert server.seen[1][4] == {"acceptParty": True, "amount": "4"}
    assert server.seen[2][4] == {"acceptQuote": True}

    for _, _, headers, raw, _ in server.seen:
        assert headers["Content-Type"] == "application/json"
        assert headers["Accept"] == "application/json"
        assert dt.datetime.fromisoformat(headers["Date"].replace("Z", "+00:00")).tzinfo is not None
        assert headers["fspiop-source"] == "team2"
        header, payload, signature = headers["Authorization"].split(".")
        header_json = _decode_segment(header)
        payload_json = _decode_segment(payload)
        assert json.loads(header_json) == {"alg": "RS256", "typ": "JWT"}
        assert payload_json == raw
        private_key.public_key().verify(
            _decode_segment(signature),
            f"{header}.{payload}".encode("ascii"),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )


def test_pivotal_loadgen_logs_http_errors_to_csv(tmp_path):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    server = MockPivotal(fail=True)
    lg = loadgen.PivotalLoadGen(
        server.url,
        {"fspId": "team2", "idType": "MSISDN", "idValue": "1", "type": "CONSUMER"},
        {"fspId": "wallet2", "idType": "MSISDN", "idValue": "2", "type": "CONSUMER"},
        "LRD", private_key, timeout=5,
    )
    csv_path = tmp_path / "pivotal-errors.csv"
    try:
        result = loadgen.run(lg, 1, 1, 0, "4", "123", "pivotal-smoke", str(csv_path),
                             out=lambda *_: None, count=1)
    finally:
        server.stop()

    assert len(result) == 1 and result[0]["outcome"] == "failed"
    assert result[0]["error"] == "sendmoney: HTTP 500 Internal Server Error errorCode=4001"
    rows = list(csv.DictReader(open(csv_path, encoding="utf-8")))
    assert len(rows) == 1 and rows[0]["error"] == "sendmoney: HTTP 500 Internal Server Error errorCode=4001"
    assert "must not be copied" not in csv_path.read_text(encoding="utf-8")


def test_pivotal_reverse_uses_payee_key_and_swaps_parties(monkeypatch, tmp_path):
    app_root = tmp_path / "switchpulse"
    app_root.mkdir()
    keys = tmp_path / "keys"
    keys.mkdir()
    wallet_key = keys / "wallet2-privatekey (1).pem"
    wallet_key.write_text("test-only placeholder")
    monkeypatch.setattr(loadgen, "ROOT", str(app_root))
    for key, value in {
        "PAYER_FSP": "team2",
        "PAYER_ID_TYPE": "MSISDN",
        "PAYER_ID_VALUE": "0123456789",
        "PAYER_KEY_FILE": "keys/team2-private-key.pem",
        "PAYEE_FSP": "wallet2",
        "PAYEE_ID_TYPE": "MSISDN",
        "PAYEE_ID_VALUE": "9883877143",
    }.items():
        monkeypatch.setenv(key, value)

    payer, payee, key_file = loadgen.pivotal_parties(reverse=True)
    assert payer == {"fspId": "wallet2", "idType": "MSISDN", "idValue": "9883877143", "type": "CONSUMER"}
    assert payee == {"fspId": "team2", "idType": "MSISDN", "idValue": "0123456789", "type": "CONSUMER"}
    assert key_file == str(wallet_key)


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
