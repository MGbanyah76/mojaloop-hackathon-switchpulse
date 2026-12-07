#!/usr/bin/env python3
"""
SwitchPulse load generator: real P2P transfers through the payer DFSP's
SDK scheme adapter outbound API or the Pivotal connector, at a fixed, capped rate.

Failure injection (Test A): a fraction of transfers use `load.failure_amount`
(default 123). The mojaloop-simulator example rules (rules/example.json, rule 1)
make the payee reject that amount with error 4001, so the hub records a real
ABORTED_REJECTED transfer. Confirm with the facilitators that the payee simulator
has this rule loaded before relying on it.

Environment (see .env.example):
  SDK mode: SDK_OUTBOUND_URL, PAYER_ID_TYPE, PAYER_ID_VALUE,
            PAYEE_ID_TYPE, PAYEE_ID_VALUE
  Pivotal mode: PIVOTAL_URL, payer/payee FSP and ID fields, PAYER_KEY_FILE

Every request is written to a CSV file (client-side view, clearly labelled).

Examples:
  python tools/loadgen.py --phase baseline --minutes 20
  python tools/loadgen.py --phase fault-A --minutes 5 --failure-fraction 0.3
  python tools/loadgen.py --mode pivotal --phase smoke --once --amount 4
  python tools/loadgen.py --mode pivotal --phase sandbox --minutes 2 --rate 0.5 --amount 4
"""
import argparse
import base64
import csv
import datetime as dt
import json
import os
import statistics
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from pulse.config import Config, load_env_file  # noqa: E402

CSV_FIELDS = ["utc_time", "phase", "home_transaction_id", "transfer_id", "amount", "injected_failure",
              "outcome", "sdk_state", "error", "client_seconds"]
DEFAULT_ENV_FILE = os.path.join(os.path.dirname(ROOT), ".env")
if not os.path.exists(DEFAULT_ENV_FILE):
    DEFAULT_ENV_FILE = os.path.join(ROOT, ".env")


def need(var):
    v = os.environ.get(var)
    if not v:
        sys.exit(f"error: environment variable {var} is not set (see .env.example)")
    return v


class LoadGen:
    def __init__(self, sdk_url, payer, payee, currency, timeout, session=None):
        self.url = sdk_url.rstrip("/")
        self.payer, self.payee = payer, payee
        self.currency = currency
        self.timeout = timeout
        self.s = session or requests.Session()
        self.lock = threading.Lock()

    def transfer(self, amount):
        """Run one transfer to completion. Returns (outcome, transfer_id, sdk_state, error, seconds)."""
        home = str(uuid.uuid4())
        body = {"homeTransactionId": home, "from": self.payer, "to": self.payee, "amountType": "SEND",
                "currency": self.currency, "amount": str(amount), "transactionType": "TRANSFER",
                "note": "switchpulse test traffic"}
        t0 = time.monotonic()
        tid, state, err = None, None, None
        try:
            r = self.s.post(f"{self.url}/transfers", json=body, timeout=self.timeout)
            data = self._json(r)
            tid, state = data.get("transferId"), data.get("currentState")
            for _ in range(3):   # continue through party / quote acceptance if auto-accept is off
                if r.status_code >= 400 or state not in ("WAITING_FOR_PARTY_ACCEPTANCE", "WAITING_FOR_QUOTE_ACCEPTANCE"):
                    break
                key = "acceptParty" if state == "WAITING_FOR_PARTY_ACCEPTANCE" else "acceptQuote"
                r = self.s.put(f"{self.url}/transfers/{tid}", json={key: True}, timeout=self.timeout)
                data = self._json(r)
                state = data.get("currentState", state)
            if r.status_code >= 400 or state != "COMPLETED":
                err = self._error(data, r)
        except requests.RequestException as e:
            err = f"request failed: {e.__class__.__name__}"
        secs = time.monotonic() - t0
        return ("completed" if err is None else "failed"), tid, state, err, round(secs, 3), home

    @staticmethod
    def _json(r):
        try:
            return r.json() or {}
        except ValueError:
            return {}

    @staticmethod
    def _error(data, r):
        le = data.get("lastError") or {}
        info = (le.get("mojaloopError") or {}).get("errorInformation") or {}
        if info:
            return f"{info.get('errorCode')} {info.get('errorDescription')}"
        if le.get("httpStatusCode"):
            return f"HTTP {le.get('httpStatusCode')}"
        if data.get("message"):
            return str(data["message"])[:120]
        return f"HTTP {r.status_code} state={data.get('currentState')}"


def pivotal_parties(reverse=False):
    payer = {"fspId": need("PAYER_FSP"), "idType": need("PAYER_ID_TYPE"), "idValue": need("PAYER_ID_VALUE")}
    payee = {"fspId": need("PAYEE_FSP"), "idType": need("PAYEE_ID_TYPE"), "idValue": need("PAYEE_ID_VALUE")}
    if reverse:
        payer, payee = payee, payer
        key_file = None
    else:
        key_file = need("PAYER_KEY_FILE")
    payer["type"] = payee["type"] = "CONSUMER"
    return payer, payee, resolve_private_key_file(key_file, payer["fspId"])


def resolve_private_key_file(configured_path, payer_fsp):
    repo_root = os.path.dirname(ROOT)
    if configured_path:
        configured = configured_path if os.path.isabs(configured_path) else os.path.join(repo_root, configured_path)
        if os.path.isfile(configured):
            return configured

    keys_dir = os.path.join(repo_root, "keys")
    matches = []
    if os.path.isdir(keys_dir):
        fsp = payer_fsp.lower()
        matches = [
            os.path.join(keys_dir, name) for name in os.listdir(keys_dir)
            if name.lower().endswith(".pem") and "private" in name.lower() and fsp in name.lower()
        ]
    if len(matches) == 1:
        return matches[0]
    sys.exit("error: Pivotal private key file is missing or ambiguous; check the key filename and payer FSP")


def load_pivotal_private_key(path):
    try:
        with open(path, "rb") as f:
            return serialization.load_pem_private_key(f.read(), password=None)
    except OSError:
        sys.exit("error: unable to read the Pivotal private key file")
    except (TypeError, ValueError):
        sys.exit("error: unable to load the Pivotal private key")


def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class PivotalLoadGen:
    def __init__(self, url, payer, payee, currency, private_key, timeout, session=None):
        self.url = url.rstrip("/")
        self.payer, self.payee = payer, payee
        self.currency = currency
        self.private_key = private_key
        self.timeout = timeout
        self.s = session or requests.Session()

    def _request(self, method, path, body):
        body_bytes = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        header_bytes = json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8")
        signing_input = f"{_b64url(header_bytes)}.{_b64url(body_bytes)}"
        signature = self.private_key.sign(
            signing_input.encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
        token = f"{signing_input}.{_b64url(signature)}"
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Date": dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "fspiop-source": self.payer["fspId"],
            "Authorization": token,
        }
        return self.s.request(method, f"{self.url}{path}", data=body_bytes, headers=headers,
                              timeout=self.timeout, allow_redirects=False)

    @staticmethod
    def _json(response):
        try:
            data = response.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _error(response, data):
        if response.status_code != 200:
            info = data.get("errorInformation") or {}
            code = info.get("errorCode") if isinstance(info, dict) else None
            code = code or data.get("errorCode")
            reason = str(response.reason or "").replace("\r", " ").replace("\n", " ")[:80]
            message = f"HTTP {response.status_code}"
            if reason:
                message += f" {reason}"
            if code:
                message += f" errorCode={code}"
            return message
        return None

    def transfer(self, amount):
        """Run one Pivotal transfer through party and quote acceptance."""
        home = str(uuid.uuid4())
        body = {
            "homeTransactionId": home,
            "from": self.payer,
            "to": self.payee,
            "amountType": "RECEIVE",
            "currency": self.currency,
            "amount": str(amount),
            "transactionType": "TRANSFER",
            "subScenario": "PERSON_TO_PERSON",
            "note": "QA Testing",
        }
        t0 = time.monotonic()
        tid, state, err = None, None, None
        try:
            response = self._request("POST", "/sendmoney", body)
            data = self._json(response)
            tid, state = data.get("transferId"), data.get("currentState")
            err = self._error(response, data)
            if err:
                err = f"sendmoney: {err}"
            if err is None and not tid:
                err = "HTTP 200 response missing transferId"
            if err is None and state != "WAITING_FOR_PARTY_ACCEPTANCE":
                err = f"unexpected state after sendmoney: {state or 'missing'}"
            if err is None:
                response = self._request("PUT", f"/sendmoney/{tid}", {"acceptParty": True, "amount": str(amount)})
                data = self._json(response)
                tid = data.get("transferId", tid)
                state = data.get("currentState", state)
                err = self._error(response, data)
                if err:
                    err = f"acceptParty: {err}"
                if err is None and state != "WAITING_FOR_QUOTE_ACCEPTANCE":
                    err = f"unexpected state after acceptParty: {state or 'missing'}"
            if err is None:
                response = self._request("PUT", f"/sendmoney/{tid}", {"acceptQuote": True})
                data = self._json(response)
                tid = data.get("transferId", tid)
                state = data.get("currentState", state)
                err = self._error(response, data)
                if err:
                    err = f"acceptQuote: {err}"
                if err is None and state != "COMPLETED":
                    err = f"unexpected final state: {state or 'missing'}"
        except requests.RequestException as e:
            err = f"request failed: {e.__class__.__name__}"
        secs = time.monotonic() - t0
        return ("completed" if err is None else "failed"), tid, state, err, round(secs, 3), home


def run(lg, rate, seconds, failure_fraction, amount, failure_amount, phase, csv_path, out=print, count=None):
    interval = 1.0 / rate
    n_total = count if count is not None else max(1, int(seconds * rate))
    every = round(1 / failure_fraction) if failure_fraction > 0 else 0
    results = []
    new = not os.path.exists(csv_path)
    fh = open(csv_path, "a", newline="")
    w = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
    if new:
        w.writeheader()
    lock = threading.Lock()

    def one(i):
        inject = bool(every) and i % every == 0
        amt = failure_amount if inject else amount
        outcome, tid, state, err, secs, home = lg.transfer(amt)
        row = {"utc_time": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "phase": phase,
               "home_transaction_id": home, "transfer_id": tid, "amount": amt, "injected_failure": inject,
               "outcome": outcome, "sdk_state": state, "error": err, "client_seconds": secs}
        with lock:
            w.writerow(row)
            fh.flush()
            results.append(row)

    out(f"{phase}: {n_total} transfers at {rate}/s for {seconds:.0f}s, failure fraction {failure_fraction} -> {csv_path}")
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(4, int(rate * 30))) as ex:
        for i in range(1, n_total + 1):
            delay = start + (i - 1) * interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            ex.submit(one, i)
    fh.close()
    ok = [r for r in results if r["outcome"] == "completed"]
    secs = sorted(r["client_seconds"] for r in ok)
    p95 = secs[int(0.95 * (len(secs) - 1))] if secs else None
    out(f"done: sent={len(results)} completed={len(ok)} failed={len(results) - len(ok)} "
        f"injected={sum(1 for r in results if r['injected_failure'])} "
        f"client p50={statistics.median(secs) if secs else None}s p95={p95}s (client-side, includes SDK time)")
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=("sdk", "pivotal"), default="sdk", help="traffic API (default: sdk)")
    ap.add_argument("--phase", required=True, help="label written to the CSV: baseline, fault-A, recovery-A, ...")
    ap.add_argument("--minutes", type=float, default=5)
    ap.add_argument("--rate", type=float, help="transfers per second (default from config)")
    ap.add_argument("--amount", help="override the configured amount for each transfer")
    ap.add_argument("--once", action="store_true", help="send exactly one transfer")
    ap.add_argument("--reverse", action="store_true", help="in Pivotal mode, use the payee as payer")
    ap.add_argument("--failure-fraction", type=float, default=0.0, help="0..1 share of transfers using the failure amount")
    ap.add_argument("--csv", default=os.path.join(ROOT, "evidence", "load-log.csv"))
    ap.add_argument("--profile")
    ap.add_argument("--env-file", default=DEFAULT_ENV_FILE)
    ap.add_argument("--allow-above-cap", action="store_true",
                    help="exceed load.max_rate_per_second (only with facilitator approval)")
    a = ap.parse_args(argv)
    load_env_file(a.env_file)
    cfg = Config.load(profile=a.profile or os.environ.get("SWITCHPULSE_PROFILE"), root=ROOT)
    ld = cfg["load"]
    rate = a.rate if a.rate is not None else float(ld["rate_per_second"])
    if rate <= 0:
        sys.exit("error: rate must be positive")
    if rate > float(ld["max_rate_per_second"]) and not a.allow_above_cap:
        sys.exit(f"error: {rate}/s is above the shared-sandbox cap of {ld['max_rate_per_second']}/s")
    if not 0 <= a.failure_fraction <= 1:
        sys.exit("error: --failure-fraction must be between 0 and 1")
    if a.reverse and a.mode != "pivotal":
        sys.exit("error: --reverse requires --mode pivotal")
    os.makedirs(os.path.dirname(a.csv), exist_ok=True)
    amount = a.amount if a.amount is not None else ld["amount"]
    if a.mode == "pivotal":
        if not need("PIVOTAL_URL").startswith("https://"):
            sys.exit("error: PIVOTAL_URL must use HTTPS")
        payer, payee, key_file = pivotal_parties(a.reverse)
        currency = need("CURRENCY")
        key = load_pivotal_private_key(key_file)
        lg = PivotalLoadGen(need("PIVOTAL_URL"), payer, payee, currency, key,
                            float(ld["request_timeout_seconds"]))
    else:
        lg = LoadGen(need("SDK_OUTBOUND_URL"),
                     {"idType": need("PAYER_ID_TYPE"), "idValue": need("PAYER_ID_VALUE")},
                     {"idType": need("PAYEE_ID_TYPE"), "idValue": need("PAYEE_ID_VALUE")},
                     ld["currency"], float(ld["request_timeout_seconds"]))
    seconds = 1.0 / rate if a.once else a.minutes * 60
    run(lg, rate, seconds, a.failure_fraction, amount, ld["failure_amount"], a.phase, a.csv,
        count=1 if a.once else None)


if __name__ == "__main__":
    main()
