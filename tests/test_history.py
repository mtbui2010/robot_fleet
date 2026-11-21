"""History: measured outcomes per (robot, goal kind): medians, health, file round trip. Made-up robots and kinds."""

import json

from robot_fleet.history import History, Record, SOURCE, median_duration, recent_failures


def rec(robot="r1", kind="paint", status="success", dur=10.0, started=True, code=None, epoch=1.0):
    return Record(robot=robot, kind=kind, status=status, duration_s=dur, started=started, code=code, epoch=epoch)


def fill(h, *recs):
    for r in recs:
        h.add(r)
    return h


def test_empty_history_has_no_estimate_and_no_failures():
    h = History()
    assert h.median_duration("r1", "paint", 5) is None and h.recent_failures("r1", "paint", 2) is False
    assert h.estimates(5) == {} and h.failing(2) == frozenset() and h.records() == []


def test_median_of_last_n_successes_only():
    h = fill(History(), rec(dur=100), rec(dur=10), rec(status="failed", dur=999, code="x"), rec(dur=20), rec(dur=30))
    assert h.median_duration("r1", "paint", 3) == 20          # the failure and the oldest success are left out
    assert h.median_duration("r1", "paint", 2) == 25
    assert median_duration([rec(started=False, status="success")], 5) is None     # a refusal is not a measured duration


def test_estimates_are_per_robot_and_kind():
    h = fill(History(), rec("r1", "paint", dur=10), rec("r2", "paint", dur=40), rec("r1", "weld", dur=7))
    assert h.estimates(5) == {("r1", "paint"): 10, ("r2", "paint"): 40, ("r1", "weld"): 7}


def test_health_neutral_below_k_failing_at_k_cleared_by_success():
    h = History()
    h.add(rec(status="failed", code="x"))
    assert not h.recent_failures("r1", "paint", 2) and h.health("r1", "paint", 2)["state"] == "neutral"      # 1 < K
    h.add(rec(status="failed", code="x"))
    assert h.recent_failures("r1", "paint", 2) and h.health("r1", "paint", 2) == {"state": "failing", "failed_in_row": 2, "counted": 2}
    h.add(rec(status="success"))
    assert not h.recent_failures("r1", "paint", 2) and h.health("r1", "paint", 2)["state"] == "ok"
    assert not h.recent_failures("r1", "weld", 2)             # another kind is untouched


def test_only_real_failures_count():
    h = fill(History(), rec(status="failed", code="x"),
             rec(status="failed", code="busy", started=False),      # refused: not started
             rec(status="aborted", code="stopped"),                 # user stop
             rec(status="failed", code="lost"))                     # liveness, not the skill
    assert not h.recent_failures("r1", "paint", 2)                  # only ONE counted failure
    h.add(rec(status="failed", code="x"))
    assert h.recent_failures("r1", "paint", 2)                      # the ignored ones neither count nor clear


def test_keeps_last_n_records_per_key():
    h = History(keep=3)
    fill(h, *[rec(dur=float(i)) for i in range(10)])
    assert [r.duration_s for r in h.records("r1", "paint")] == [7.0, 8.0, 9.0]


def test_persistence_round_trip_and_label(tmp_path):
    f = tmp_path / "h.json"
    h = fill(History(str(f)), rec(dur=12.5, epoch=5.0), rec("r2", "weld", status="failed", code="x", epoch=6.0))
    raw = json.loads(f.read_text())
    assert raw["source"] == SOURCE and len(raw["records"]) == 2
    back = History(str(f))
    assert back.records() == h.records() and back.warnings == [] and back.median_duration("r1", "paint", 5) == 12.5


def test_missing_file_is_empty_and_no_path_writes_nothing(tmp_path):
    assert History(str(tmp_path / "none.json")).records() == []
    fill(History(), rec())
    assert list(tmp_path.iterdir()) == []


def test_corrupt_file_is_ignored_with_a_warning_and_set_aside(tmp_path):
    f = tmp_path / "h.json"
    f.write_text("{not json")
    h = History(str(f))
    assert h.records() == [] and h.warnings and "ignored" in h.warnings[0]
    assert (tmp_path / "h.json.corrupt").read_text() == "{not json" and not f.exists()
    h.add(rec())                                             # and a fresh file is written afterwards
    assert History(str(f)).records() == h.records()


def test_wrong_shape_file_is_corrupt_too(tmp_path):
    f = tmp_path / "h.json"
    f.write_text(json.dumps({"source": SOURCE, "records": [{"robot": "r1"}]}))
    assert History(str(f)).warnings and History(str(f)).records() == []


def test_recent_failures_zero_k_is_never_failing():
    assert recent_failures([rec(status="failed", code="x")], 0) is False
