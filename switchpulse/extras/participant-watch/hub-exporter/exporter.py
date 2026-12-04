"""
hub-exporter: reads each DFSP's position and net debit cap from the Mojaloop
central-ledger admin API and publishes them as Prometheus metrics.

Metrics
  hub_participant_position{participant, currency}       current net position
  hub_participant_ndc{participant, currency}            net debit cap (NET_DEBIT_CAP limit)
  hub_participant_ndc_alarm_pct{participant, currency}  hub's own alarm percentage for the limit
  hub_admin_api_up                                      1 if the last poll of the admin API worked
"""
import logging
import os
import time

import requests
import yaml
from prometheus_client import Gauge, start_http_server

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("hub-exporter")

CONFIG_PATH = os.environ.get("HUB_EXPORTER_CONFIG", "/config/config.yaml")
cfg = yaml.safe_load(open(CONFIG_PATH))

API = cfg["admin_api"].rstrip("/")
POLL = float(cfg.get("poll_seconds", 10))
TIMEOUT = float(cfg.get("timeout_seconds", 5))
HEADERS = dict(cfg.get("headers") or {})
auth_token = os.environ.get("SWITCHPULSE_ADMIN_API_TOKEN")
if auth_token:
    HEADERS["Authorization"] = f"Bearer {auth_token}"
EXCLUDE = set(cfg.get("exclude_participants", ["Hub", "hub"]))

position = Gauge("hub_participant_position", "Net position of the DFSP", ["participant", "currency"])
ndc = Gauge("hub_participant_ndc", "Net debit cap of the DFSP", ["participant", "currency"])
alarm = Gauge("hub_participant_ndc_alarm_pct", "Alarm percentage configured on the limit", ["participant", "currency"])
reserved = Gauge("hub_participant_reserved", "Reserved position of the DFSP", ["participant", "currency"])
settlement = Gauge("hub_participant_settlement", "Settlement account balance of the DFSP", ["participant", "currency"])
liquidity_cover = Gauge("hub_participant_liquidity_cover", "Usable settlement liquidity cover", ["participant", "currency"])
effective_limit = Gauge("hub_participant_effective_limit", "Minimum of NDC and liquidity cover", ["participant", "currency"])
utilisation = Gauge("hub_participant_utilisation_pct", "Effective-limit utilisation percentage", ["participant", "currency"])
minutes_to_limit = Gauge("hub_participant_minutes_to_limit", "Forecast minutes until effective limit", ["participant", "currency"])
api_up = Gauge("hub_admin_api_up", "1 if the last admin API poll succeeded")


def get(path):
    r = requests.get(f"{API}{path}", headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()


def participants():
    """Participants from config, or every active DFSP the hub knows about."""
    if cfg.get("participants"):
        return cfg["participants"]
    return [p["name"] for p in get("/participants")
            if p.get("isActive", 1) and p["name"] not in EXCLUDE]


def poll():
    for name in participants():
        try:
            pos = get(f"/participants/{name}/positions")
            for item in pos if isinstance(pos, list) else [pos]:
                if item.get("value") is not None:
                    position.labels(name, item["currency"]).set(float(item["value"]))
            accounts = get(f"/participants/{name}/accounts")
            values = {}
            for account in accounts if isinstance(accounts, list) else [accounts]:
                currency = account.get("currency")
                kind = account.get("ledgerAccountType")
                value = account.get("value")
                if currency is None or kind is None or value is None:
                    continue
                if kind == "POSITION":
                    position.labels(name, currency).set(float(value))
                    if account.get("reservedValue") is not None:
                        reserved.labels(name, currency).set(float(account["reservedValue"]))
                    values[currency] = {"position": float(value), "reserved": float(account.get("reservedValue") or 0)}
                elif kind == "SETTLEMENT":
                    settlement.labels(name, currency).set(float(value))
                    values.setdefault(currency, {})["settlement"] = float(value)
            limits = get(f"/participants/{name}/limits")
            for item in limits if isinstance(limits, list) else [limits]:
                lim = item.get("limit", {})
                if lim.get("type") == "NET_DEBIT_CAP":
                    ndc.labels(name, item["currency"]).set(float(lim["value"]))
                    values.setdefault(item["currency"], {})["ndc"] = float(lim["value"])
                    if lim.get("alarmPercentage") is not None:
                        alarm.labels(name, item["currency"]).set(float(lim["alarmPercentage"]))
            for currency, vals in values.items():
                settlement_value = vals.get("settlement")
                ndc_value = vals.get("ndc")
                cover = None if settlement_value is None else -1 * settlement_value
                if cover is not None:
                    liquidity_cover.labels(name, currency).set(cover)
                if ndc_value is not None and cover is not None:
                    limit = min(ndc_value, cover)
                    effective_limit.labels(name, currency).set(limit)
                    effective_position = vals.get("position", 0) + vals.get("reserved", 0)
                    if limit != 0:
                        utilisation.labels(name, currency).set(100.0 * effective_position / limit)
        except requests.RequestException as e:
            log.warning("could not read %s: %s", name, e)


if __name__ == "__main__":
    start_http_server(int(cfg.get("listen_port", 9200)))
    log.info("polling %s every %ss", API, POLL)
    while True:
        try:
            poll()
            api_up.set(1)
        except Exception as e:  # keep running whatever happens; the up metric shows the failure
            api_up.set(0)
            log.error("poll failed: %s", e)
        time.sleep(POLL)
