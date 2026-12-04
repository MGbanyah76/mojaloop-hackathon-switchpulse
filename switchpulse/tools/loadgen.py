#!/usr/bin/env python3
"""
SwitchPulse load generator: real P2P transfers through the payer DFSP's
SDK scheme adapter outbound API (POST /transfers), at a fixed, capped rate.

Failure injection (Test A): a fraction of transfers use `load.failure_amount`
(default 123). The mojaloop-simulator example rules (rules/example.json, rule 1)
make the payee reject that amount with error 4001, so the hub records a real
ABORTED_REJECTED transfer. Confirm with the facilitators that the payee simulator
has this rule loaded before relying on it.

Environment (see .env.example):
  SDK_OUTBOUND_URL   payer SDK scheme adapter outbound API, e.g. http://payer-sdk:4001
  PAYER_ID_TYPE, PAYER_ID_VALUE, PAYEE_ID_TYPE, PAYEE_ID_VALUE

Every request is written to a CSV file (client-side view, clearly labelled).

Examples:
  python tools/loadgen.py --phase baseline --minutes 20
  python tools/loadgen.py --phase fault-A --minutes 5 --failure-fraction 0.3
"""
import argparse
import csv
import datetime as dt
import os
import statistics
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from pulse.config import Config, load_env_file  # noqa: E402

CSV_FIELDS = ["utc_time", "phase", "home_transaction_id", "transfer_id", "amount", "injected_failure",
              "outcome", "sdk_state", "error", "client_seconds"]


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


def run(lg, rate, seconds, failure_fraction, amount, failure_amount, phase, csv_path, out=print):
    interval = 1.0 / rate
    n_total = max(1, int(seconds * rate))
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
    ap.add_argument("--phase", required=True, help="label written to the CSV: baseline, fault-A, recovery-A, ...")
    ap.add_argument("--minutes", type=float, default=5)
    ap.add_argument("--rate", type=float, help="transfers per second (default from config)")
    ap.add_argument("--failure-fraction", type=float, default=0.0, help="0..1 share of transfers using the failure amount")
    ap.add_argument("--csv", default=os.path.join(ROOT, "evidence", "load-log.csv"))
    ap.add_argument("--profile")
    ap.add_argument("--env-file", default=os.path.join(ROOT, ".env"))
    ap.add_argument("--allow-above-cap", action="store_true",
                    help="exceed load.max_rate_per_second (only with facilitator approval)")
    a = ap.parse_args(argv)
    load_env_file(a.env_file)
    cfg = Config.load(profile=a.profile or os.environ.get("SWITCHPULSE_PROFILE"), root=ROOT)
    ld = cfg["load"]
    rate = a.rate or float(ld["rate_per_second"])
    if rate <= 0:
        sys.exit("error: rate must be positive")
    if rate > float(ld["max_rate_per_second"]) and not a.allow_above_cap:
        sys.exit(f"error: {rate}/s is above the shared-sandbox cap of {ld['max_rate_per_second']}/s")
    if not 0 <= a.failure_fraction <= 1:
        sys.exit("error: --failure-fraction must be between 0 and 1")
    os.makedirs(os.path.dirname(a.csv), exist_ok=True)
    lg = LoadGen(need("SDK_OUTBOUND_URL"),
                 {"idType": need("PAYER_ID_TYPE"), "idValue": need("PAYER_ID_VALUE")},
                 {"idType": need("PAYEE_ID_TYPE"), "idValue": need("PAYEE_ID_VALUE")},
                 ld["currency"], float(ld["request_timeout_seconds"]))
    run(lg, rate, a.minutes * 60, a.failure_fraction, ld["amount"], ld["failure_amount"], a.phase, a.csv)


if __name__ == "__main__":
    main()
