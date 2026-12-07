"""check / baseline / deploy / incident against a mock Grafana API backed by the
simulated ledger database (fixtures.py). Network calls are real HTTP to localhost."""
import datetime as dt
import os

import pytest
import yaml

from pulse.commands import baseline, check, deploy, incident
from pulse.config import Config
from pulse.grafana import Grafana, GrafanaError
from tests.fixtures import NOW, LedgerDB, MockGrafana

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
END = NOW.replace(tzinfo=dt.timezone.utc).timestamp()

PROM = {"P95_prepare": 0.42, "P95_fulfil": 0.31, "N_prepare": 1180.0, "N_fulfil": 1160.0,
        "CB": 0.05, "CBD": {"payeefsp": 0.06, "payerfsp": 0.04},
        "PH_discovery": 0.03, "PH_transfer_prepare": 0.09, "PH_transfer_fulfil": 0.07, "S": 100.0}


def cfg_for(tmp_path, **over):
    data = yaml.safe_load(open(os.path.join(ROOT, "config", "switchpulse.yaml")))
    data["grafana"]["prometheus_uid"], data["grafana"]["mysql_uid"] = "prom1", "my1"
    data["baseline"]["file"] = str(tmp_path / "baseline.yaml")
    data.update(over)
    return Config(data, ROOT)


@pytest.fixture
def ledger():
    db = LedgerDB()
    for i in range(98):   # 20 minutes of normal traffic, 2 failures
        t = NOW - dt.timedelta(seconds=12 * i + 5)
        db.add(f"n{i}", "payerfsp", "payeefsp", t, "committed")
    db.add("f1", "payerfsp", "payeefsp", NOW - dt.timedelta(minutes=2), "rejected", error=(4001, "liquidity"))
    db.add("f2", "payerfsp", "payeefsp", NOW - dt.timedelta(minutes=12), "expired")
    return db


@pytest.fixture
def grafana(ledger):
    mg = MockGrafana(ledger, PROM)
    yield mg
    mg.stop()


def client(mg, token="test-token"):
    return Grafana(url=mg.url, token=token)


def test_check_passes_and_reports_metrics(tmp_path, grafana):
    lines = []
    n = check(cfg_for(tmp_path), client(grafana), out=lines.append)
    text = "\n".join(lines)
    assert n == 0, text
    assert "[ok]   moja_ml_tx_transfer_prepare_count" in text and "all required tables present" in text


def test_check_flags_wrong_metric_and_uid(tmp_path, grafana):
    cfg = cfg_for(tmp_path)
    cfg.d["metrics"]["latency_legs"][0]["metric"] = "moja_tx_transfer"
    lines = []
    assert check(cfg, client(grafana), out=lines.append) >= 1
    assert "moja_tx_transfer_count not found" in "\n".join(lines)
    cfg = cfg_for(tmp_path)
    cfg.d["grafana"]["mysql_uid"] = "nope"
    lines = []
    assert check(cfg, client(grafana), out=lines.append) >= 1


def test_check_rejects_bad_token(tmp_path, grafana):
    lines = []
    assert check(cfg_for(tmp_path), client(grafana, "wrong"), out=lines.append) == 1
    assert "401" in "\n".join(lines)


def test_baseline_measures_and_saves(tmp_path, grafana):
    cfg = cfg_for(tmp_path)
    doc = baseline(cfg, client(grafana), end=END, out=lambda *_: None)
    v = doc["values"]
    assert v["finished_transfers"] == 100 and v["failed_transfers"] == 2      # 98 ok + f1 + f2 in 20 min
    assert v["failure_pct"] == pytest.approx(2.0)
    assert v["p95_seconds"] == 0.42
    assert v["p95_seconds_by_leg"] == {"prepare": 0.42, "fulfil": 0.31}
    assert v["latency_samples_by_leg"] == {"prepare": 1180.0, "fulfil": 1160.0}
    assert v["phase_avg_seconds"]["transfer_prepare"] == 0.09
    assert v["callback_avg_seconds_by_dfsp"] == {"payeefsp": 0.06, "payerfsp": 0.04}
    saved = yaml.safe_load(open(tmp_path / "baseline.yaml"))
    assert saved["window"]["minutes"] == 20 and saved["forced"] is False
    cfg2 = Config(cfg.d, ROOT)                                     # reload picks the baseline up
    assert cfg2.failure_threshold() == pytest.approx(7.0)          # 2 % + 5 margin
    assert cfg2.latency_threshold() == pytest.approx(0.84)         # 0.42 x 2


def test_baseline_refuses_thin_or_blind_windows(tmp_path, grafana):
    cfg = cfg_for(tmp_path)
    cfg.d["baseline"]["min_completed_transfers"] = 500
    with pytest.raises(ValueError, match="not saved"):
        baseline(cfg, client(grafana), end=END, out=lambda *_: None)
    assert not (tmp_path / "baseline.yaml").exists()
    grafana.prom["N_prepare"] = None                              # no prepare-leg latency samples
    cfg.d["baseline"]["min_completed_transfers"] = 10
    with pytest.raises(ValueError):
        baseline(cfg, client(grafana), end=END, out=lambda *_: None)
    grafana.prom["N_prepare"], grafana.prom["P95_prepare"] = 100.0, 5.0
    grafana.prom["N_fulfil"], grafana.prom["P95_fulfil"] = 100.0, 5.0
    with pytest.raises(ValueError):
        baseline(cfg, client(grafana), end=END, out=lambda *_: None)


def test_deploy_creates_everything_and_is_idempotent(tmp_path, grafana, monkeypatch):
    monkeypatch.setenv("ALERT_WEBHOOK_URL", "https://hooks.example/abc")
    cfg = cfg_for(tmp_path, team="team4")
    grafana.folders[cfg.folder_uid] = {"uid": cfg.folder_uid, "title": "Team 4"}
    gf = client(grafana)
    deploy(cfg, gf, out=lambda *_: None)
    assert "team4-switchpulse-folder" in grafana.folders
    assert "team4-switchpulse" in grafana.dashboards
    cp = grafana.contact_points["team4-sp-cp"]
    assert cp["settings"]["url"] == "https://hooks.example/abc"
    assert len(grafana.rules) == 15                                  # Challenge 1–3 rules without a baseline
    assert grafana.group_intervals == {"team4-switchpulse-folder/rule-groups/switchpulse-team4": 30}
    assert not grafana.policies_touched
    prov = [h for (m, p, h) in grafana.calls if p.startswith("/api/v1/provisioning") and m in ("POST", "PUT")]
    assert all(h.get("X-Disable-Provenance") == "true" for h in prov)
    # second deploy with a baseline: rules updated, new ones added, nothing duplicated
    baseline(cfg, gf, end=END, out=lambda *_: None)
    deploy(Config(cfg.d, ROOT), gf, out=lambda *_: None)
    assert len(grafana.rules) == 18
    # if a rule is no longer generated it is removed (here: drop the baseline again)
    os.remove(tmp_path / "baseline.yaml")
    deploy(Config(cfg.d, ROOT), gf, out=lambda *_: None)
    assert len(grafana.rules) == 15


def test_deploy_refuses_without_secret_or_uids(tmp_path, grafana, monkeypatch):
    monkeypatch.delenv("ALERT_WEBHOOK_URL", raising=False)
    with pytest.raises(ValueError, match="ALERT_WEBHOOK_URL"):
        deploy(cfg_for(tmp_path), client(grafana), out=lambda *_: None)
    cfg = cfg_for(tmp_path)
    cfg.d["grafana"]["mysql_uid"] = "CHANGE_ME"
    with pytest.raises(ValueError, match="mysql_uid"):
        deploy(cfg, client(grafana), out=lambda *_: None)
    assert grafana.rules == {}


def test_sandbox_deploy_uses_existing_folder_and_default_policy(tmp_path, grafana):
    cfg = cfg_for(tmp_path, team="team2", ledger_db={"enabled": False})
    cfg.d["grafana"]["folder_uid"] = "existing-team2"
    cfg.d["grafana"]["folder"] = "hackathon-team2"
    cfg.d["grafana"]["contact_point"]["mode"] = "default-policy"
    grafana.folders["existing-team2"] = {"uid": "existing-team2", "title": "hackathon-team2"}
    deploy(cfg, client(grafana), out=lambda *_: None)
    assert "existing-team2" in grafana.folders
    assert not grafana.contact_points
    assert all("notification_settings" not in rule for rule in grafana.rules.values())
    assert all("rawSql" not in rule["data"][0]["model"] for rule in grafana.rules.values())
    assert not grafana.policies_touched


def test_deploy_api_refusal_writes_manual_fallback(tmp_path, grafana, monkeypatch):
    monkeypatch.setenv("ALERT_WEBHOOK_URL", "https://hooks.example/abc")
    cfg = cfg_for(tmp_path)
    cfg.root = str(tmp_path)
    cfg.d["grafana"]["folder_uid"] = "existing"
    grafana.folders["existing"] = {"uid": "existing", "title": "SwitchPulse"}
    gf = client(grafana)

    def refuse(*_args, **_kwargs):
        raise GrafanaError("HTTP 403 forbidden")

    monkeypatch.setattr(gf, "put_dashboard", refuse)
    lines = []
    assert deploy(cfg, gf, out=lines.append) is False
    assert (tmp_path / "build" / "dashboard-import.json").exists()
    assert (tmp_path / "build" / "alert-rules.json").exists()
    assert any("HTTP 403" in line for line in lines)
    assert any("Manual steps:" in line for line in lines)


def test_incident_lists_affected_scope(tmp_path, grafana):
    text = incident(cfg_for(tmp_path), client(grafana), minutes=15, out=lambda *_: None)
    assert "| f1 | payerfsp | payeefsp |" in text and "4001" in text
    assert "| f2 |" in text and "EXPIRED_RESERVED" in text
