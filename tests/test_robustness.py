"""Robustness of the files a job leaves behind, and of the config that guards them.

Every one of these was measured before it was fixed: a torn queue line used to take down `make
queue`, `make approve` and the browser view's job list; a config that could never fire left the auto
lane on; and `-n 0` / `--drift-from` past the end produced a green run that never replays anything.
"""
import copy
import json

import pytest

from harness import human, receipts
from harness.alarm import ActionRateAlarm
from harness.config import lanes as lanes_cfg
from harness.scoring import novelty_from_precedents

GOOD = {"job_id": "j-1", "status": "pending", "lane": "halt", "queued_at": "2026-12-10T10:00:00+00:00",
        "reason": "r", "decider": "knife.switchblade/takedown", "verifier": "other.allowed/no_action"}


def test_a_torn_queue_line_does_not_take_away_the_other_entries():
    p = human.queue_path()
    p.write_text(json.dumps(GOOD) + "\n" + '{"job_id": "j-2", "status": "pen')   # crash mid-append
    assert list(human.pending()) == ["j-1"]
    bad = human.unreadable()
    assert [b["line"] for b in bad] == [2] and "Unterminated string" in bad[0]["reason"]


def test_an_entry_appended_after_a_torn_line_is_not_glued_onto_it():
    p = human.queue_path()
    p.write_text(json.dumps(GOOD) + "\n" + '{"job_id": "j-2", "status": "pen')   # no trailing newline
    human.enqueue({**GOOD, "job_id": "j-3", "queued_at": "2026-12-10T11:00:00+00:00"})
    assert set(human.pending()) == {"j-1", "j-3"}
    assert human.newest_pending() == "j-3"


def test_newest_pending_goes_by_queue_time_not_by_insertion_order():
    human.enqueue({**GOOD, "job_id": "late", "queued_at": "2026-12-10T09:00:00+00:00"})
    human.enqueue({**GOOD, "job_id": "early", "queued_at": "2026-12-10T08:00:00+00:00"})
    assert human.newest_pending() == "late"


def test_receipt_writes_are_atomic_and_leave_no_temp_files():
    p = receipts.write({"job_id": "j-atomic", "listing_id": "L-1", "tool_calls": [], "writes": []})
    assert p.exists() and [f.name for f in p.parent.glob(".*.tmp")] == []
    assert json.loads(p.read_text())["job_id"] == "j-atomic"


def test_a_write_that_fails_mid_way_keeps_the_previous_receipt(monkeypatch):
    base = {"job_id": "j-keep", "listing_id": "L-1", "tool_calls": [], "writes": []}
    p = receipts.write(dict(base))
    before = p.read_text()

    def boom(*a, **k):
        raise OSError("no space left on device")

    monkeypatch.setattr(receipts.os, "replace", boom)
    with pytest.raises(OSError):
        receipts.write({**base, "lane": "auto"})
    assert p.read_text() == before
    assert [f.name for f in p.parent.glob(".*.tmp")] == []


def test_a_corrupt_receipt_is_named_not_a_bare_json_error():
    p = receipts.receipts_dir() / "j-broken.json"
    p.write_text('{"job_id": "j-broken", "tool_ca')
    with pytest.raises(receipts.ReceiptCorrupt) as e:
        receipts.load("j-broken")
    assert "not valid JSON" in str(e.value) and "j-broken.json" in str(e.value)


@pytest.mark.parametrize("patch,needle", [
    ({"factor": 0}, "factor must be > 0"),
    ({"factor": -1}, "factor must be > 0"),
    ({"window": 10, "min_samples": 50}, "can never fire"),
    ({"window": 0}, "window must be >= 1"),
    ({"min_samples": 0}, "min_samples must be >= 1"),
    ({"baseline": -0.1}, "baseline must be >= 0"),
])
def test_an_alarm_band_that_cannot_work_is_refused(patch, needle):
    cfg = {"baseline": 0.25, "factor": 2.0, "window": 100, "min_samples": 100} | patch
    with pytest.raises(ValueError, match=needle):
        ActionRateAlarm({"takedown_rate": cfg})


def test_the_shipped_alarm_config_is_accepted():
    a = ActionRateAlarm()
    assert (a.baseline, a.factor, a.window.maxlen, a.min_samples) == (0.25, 2.0, 100, 100)


def test_min_samples_equal_to_the_window_is_allowed():
    ActionRateAlarm({"takedown_rate": {"baseline": 0.25, "factor": 2, "window": 5, "min_samples": 5}})


@pytest.mark.parametrize("saturation", [0, -0.5])
def test_novelty_refuses_a_saturation_that_would_divide_by_zero(saturation):
    with pytest.raises(ValueError, match="saturation must be > 0"):
        novelty_from_precedents([{"action": "takedown", "similarity": 0.9}], "takedown", saturation=saturation)


@pytest.mark.parametrize("argv", [["-n", "0"], ["-n", "-3"], ["-n", "10", "--drift", "--drift-from", "500"],
                                  ["-n", "10", "--drift", "--drift-from", "0"]])
def test_replay_refuses_a_sweep_that_would_not_replay_anything(argv):
    from eval.replay import main as replay_main
    with pytest.raises(SystemExit) as e:
        replay_main(argv)
    assert e.value.code == 2


def test_replay_still_runs_a_small_valid_sweep(tmp_path):
    from eval.replay import main as replay_main
    assert replay_main(["-n", "12", "--drift", "--drift-from", "5"]) == 0
    s = json.loads((receipts.receipts_dir() / "replay-summary.json").read_text())
    assert s["n"] == 12 and s["drift_from"] == 5


def test_eval_refuses_an_empty_golden_set(monkeypatch, capsys):
    from eval import run_eval
    monkeypatch.setattr(run_eval, "load_golden", lambda rel: [])
    assert run_eval.main([]) == 2
    assert "golden set is empty" in capsys.readouterr().out


def test_lanes_config_still_loads_and_scores(monkeypatch):
    """The validation above must not touch the shipped config."""
    cfg = lanes_cfg()
    assert cfg["version"] == "lanes@1.0.0" and cfg["thresholds"]["auto_min"] == 0.90
    assert copy.deepcopy(cfg)["weights"]["novelty"] == 0.10
