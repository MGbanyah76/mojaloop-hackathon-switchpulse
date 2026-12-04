"""SQL logic tests on the simulated central-ledger database (see fixtures.py)."""
import datetime as dt

import pytest

from pulse.config import Config
from pulse.queries import Sql
from tests.fixtures import NOW, LedgerDB

T = lambda s: NOW - dt.timedelta(seconds=s)   # noqa: E731  (s seconds before "now")


@pytest.fixture
def sql():
    return Sql(Config.load()["states"])


def test_failure_rate_counts_transfers_correctly(sql):
    db = LedgerDB()
    for i in range(8):
        db.add(f"ok{i}", "payerfsp", "payeefsp", T(120), "committed")
    db.add("rej1", "payerfsp", "payeefsp", T(100), "rejected", error=(5101, "Payee rejected"))
    db.add("exp1", "payerfsp", "payeefsp", T(100), "expired")
    r = db.run_mysql(sql.failure_summary(Sql.window(5)))[0]
    assert (r["completed"], r["failed"]) == (8, 2)
    assert r["failure_pct"] == pytest.approx(20.0)


def test_duplicate_state_rows_do_not_double_count(sql):
    db = LedgerDB()
    db.add("ok1", "a", "b", T(60), "committed", duplicate_final=True)
    db.add("rej1", "a", "b", T(60), "rejected", duplicate_final=True)
    r = db.run_mysql(sql.failure_summary(Sql.window(5)))[0]
    assert (r["completed"], r["failed"], r["failure_pct"]) == (1, 1, 50.0)


def test_in_flight_and_old_transfers_are_excluded(sql):
    db = LedgerDB()
    db.add("live", "a", "b", T(30), "inflight")              # still RESERVED: not finished
    db.add("old", "a", "b", T(3600), "rejected")             # outside the 5-minute window
    db.add("ok", "a", "b", T(30), "committed")
    r = db.run_mysql(sql.failure_summary(Sql.window(5)))[0]
    assert (r["completed"], r["failed"], r["failure_pct"]) == (1, 0, 0.0)


def test_no_traffic_is_null_not_zero(sql):
    db = LedgerDB()
    r = db.run_mysql(sql.failure_summary(Sql.window(5)))[0]
    assert r["failure_pct"] is None            # never "0 % failures" when nothing happened
    assert db.run_mysql(sql.failure_pct_only(Sql.window(5), min_finished=10)) == []   # alert gets NoData


def test_minimum_volume_suppresses_noisy_windows(sql):
    db = LedgerDB()
    db.add("r1", "a", "b", T(30), "rejected")
    db.add("ok", "a", "b", T(30), "committed")
    assert db.run_mysql(sql.failure_pct_only(Sql.window(5), min_finished=10)) == []
    assert db.run_mysql(sql.failure_pct_only(Sql.window(5), min_finished=2))[0]["failure_pct"] == 50.0


def test_corridor_breakdown_names_payer_and_payee(sql):
    db = LedgerDB()
    for i in range(10):
        db.add(f"ab{i}", "dfspA", "dfspB", T(60), "committed")
    for i in range(6):
        db.add(f"ac{i}", "dfspA", "dfspC", T(60), "rejected" if i < 3 else "committed")
    rows = db.run_mysql(sql.failure_by_corridor(Sql.window(5), min_finished=5))
    by = {(r["payer"], r["payee"]): r for r in rows}
    assert by[("dfspA", "dfspC")]["failure_pct"] == pytest.approx(50.0)
    assert by[("dfspA", "dfspB")]["failure_pct"] == 0.0
    assert rows[0]["payee"] == "dfspC"        # worst corridor first
    rows = db.run_mysql(sql.failure_by_corridor(Sql.window(5), min_finished=7, pct_only=True))
    assert [(r["payer"], r["payee"]) for r in rows] == [("dfspA", "dfspB")]   # dfspC corridor below volume
    assert set(rows[0]) == {"payer", "payee", "failure_pct"}                    # one numeric column for alerting


def test_error_codes_found_through_transfer_id(sql):
    """central-ledger links transferError to the intermediate state change; joining on
    transferStateChangeId (the old kit's bug) would lose the code."""
    db = LedgerDB()
    db.add("r1", "a", "b", T(60), "rejected", error=(4001, "Payer FSP insufficient liquidity"))
    db.add("r2", "a", "b", T(60), "rejected", error=(4001, "Payer FSP insufficient liquidity"))
    db.add("e1", "a", "c", T(60), "expired")
    rows = db.run_mysql(sql.failures_by_error(Sql.window(5)))
    by = {r["error_code"]: r for r in rows}
    assert by[4001]["transfers"] == 2 and by[4001]["description"] == "Payer FSP insufficient liquidity"
    assert by[0]["transfers"] == 1            # expired without an error record
    old_join = db.run_mysql("""SELECT COUNT(*) AS n FROM transferStateChange tsc
        JOIN transferError te ON te.transferStateChangeId = tsc.transferStateChangeId
        WHERE tsc.transferStateId = 'ABORTED_REJECTED'""")[0]["n"]
    assert old_join == 0                      # demonstrates the fixed bug


def test_affected_transfers_lists_only_failures_and_filters_participant(sql):
    db = LedgerDB()
    db.add("ok", "a", "b", T(60), "committed")
    db.add("f1", "a", "b", T(60), "rejected", amount=123, error=(4001, "x"))
    db.add("f2", "c", "d", T(60), "expired")
    rows = db.run_mysql(sql.affected_transfers(Sql.window(5)))
    assert {r["transfer_id"] for r in rows} == {"f1", "f2"}
    f1 = next(r for r in rows if r["transfer_id"] == "f1")
    assert (f1["payer"], f1["payee"], f1["error_code"], f1["state"]) == ("a", "b", 4001, "ABORTED_REJECTED")
    rows = db.run_mysql(sql.affected_transfers(Sql.window(5), "'^(d)$'"))
    assert [r["transfer_id"] for r in rows] == ["f2"]
    rows = db.run_mysql(sql.affected_transfers(Sql.window(5), "'^.*$'"))   # Grafana "All"
    assert len(rows) == 2


def test_participant_liquidity_effective_limit_and_reserved(sql):
    db = LedgerDB()
    db.set_participant_liquidity("payeefsp", position=60, reserved=10, ndc=100,
                                 settlement_value=-120)
    row = db.run_mysql(sql.participant_liquidity())[0]
    assert row["effective_position"] == 70
    assert row["liquidity_cover"] == 120
    assert row["effective_limit"] == 100
    assert row["binding_limit"] == "NET_DEBIT_CAP"
    assert row["headroom"] == 30
    assert row["utilisation_pct"] == pytest.approx(70.0)


def test_participant_missing_ndc_or_settlement_is_no_data(sql):
    db = LedgerDB()
    db.set_participant_liquidity("payerfsp", position=40, reserved=5, ndc=None,
                                 settlement_value=0)
    row = db.run_mysql(sql.participant_liquidity())[0]
    assert row["binding_limit"] == "NO_DATA"
    assert row["effective_limit"] is None
    assert row["headroom"] is None
    assert row["utilisation_pct"] is None


def test_stuck_reserved_and_affected_participant(sql):
    db = LedgerDB()
    db.add("stuck", "payerfsp", "payeefsp", T(180), "inflight")
    rows = db.run_mysql(sql.participant_stuck(Sql.window(5), stuck_seconds=60))
    assert rows == [{"payee": "payeefsp", "stuck_transfers": 1}]
    affected = db.run_mysql(sql.participant_affected_transfers(Sql.window(5), "payeefsp"))
    assert [r["transfer_id"] for r in affected] == ["stuck"]
    assert affected[0]["role"] == "payee"

    db.add("done", "payerfsp", "payeefsp", T(30), "committed")
    rows = db.run_mysql(sql.participant_stuck(Sql.window(5), stuck_seconds=60))
    assert rows == [{"payee": "payeefsp", "stuck_transfers": 1}]


def test_durations_by_corridor(sql):
    db = LedgerDB()
    db.add("q1", "a", "b", T(100), "committed", secs=1)
    db.add("q2", "a", "b", T(100), "committed", secs=5)
    db.add("q3", "a", "c", T(100), "committed", secs=2)
    db.add("r1", "a", "b", T(100), "rejected", secs=9)        # failures are not timed
    rows = db.run_mysql(sql.durations_by_corridor(Sql.window(5), slow_seconds=3))
    by = {(r["payer"], r["payee"]): r for r in rows}
    ab = by[("a", "b")]
    assert (ab["transfers"], ab["avg_seconds"], ab["max_seconds"], ab["slow_transfers"]) == (2, 3.0, 5, 1)
    assert rows[0]["payee"] == "b"


def test_grafana_time_filter_and_minute_buckets(sql):
    db = LedgerDB()
    db.add("a1", "a", "b", NOW - dt.timedelta(minutes=3, seconds=10), "committed")
    db.add("a2", "a", "b", NOW - dt.timedelta(minutes=3, seconds=20), "rejected")
    db.add("a3", "a", "b", NOW - dt.timedelta(minutes=1), "committed")
    q = sql.failure_pct_per_minute("$__timeGroupAlias(tsc.createdDate, '1m')", 1.0, 6.0)
    rows = db.run_mysql(q, NOW - dt.timedelta(minutes=10), NOW)
    assert [r["Failure %"] for r in rows] == [50.0, 0.0]
    assert rows[0]["Alert threshold"] == 6.0 and rows[0]["Baseline"] == 1.0
    out = db.run_mysql(sql.outcomes_per_minute("$__timeGroupAlias(tsc.createdDate, '1m')"),
                       NOW - dt.timedelta(minutes=10), NOW)
    assert [(r["Completed"], r["Failed"]) for r in out] == [(1, 1), (1, 0)]
