from harness.alarm import ActionRateAlarm
from harness.scoring import AUTO, HALT, HUMAN, novelty_from_precedents, score

PREC = [{"id": "P-1", "action": "takedown", "similarity": 0.9}]


def v(subclass="knife.switchblade", action="takedown", conf=0.97):
    return {"subclass": subclass, "action": action, "confidence": conf, "citations": ["KNV-1.1"], "rationale": "x"}


def test_auto_lane_high_confidence_reversible():
    s = score(verdict=v(), verifier=v(), precedents=PREC)
    assert s.lane == AUTO and s.value >= 0.9


def test_human_lane_mid_score():
    s = score(verdict=v(conf=0.84), verifier=v(conf=0.84), precedents=PREC)
    assert s.lane == HUMAN and 0.7 <= s.value < 0.9


def test_halt_lane_low_score():
    s = score(verdict=v(conf=0.6), verifier=v(conf=0.6), precedents=PREC)
    assert s.lane == HALT


def test_irreversible_forces_human():
    s = score(verdict=v(action="suspend_seller"), verifier=v(action="suspend_seller"),
              precedents=[{"id": "P", "action": "suspend_seller", "similarity": 1.0}])
    assert s.lane == HUMAN and any("irreversible" in r for r in s.reasons)


def test_verifier_disagreement_halts():
    s = score(verdict=v("alcohol.beverage"),
              verifier=v("alcohol.empty_collectible", "no_action"), precedents=PREC)
    assert s.lane == HALT and "verifier disagrees" in s.reasons[0]


def test_schema_failure_halts():
    assert score(verdict=None, verifier=None, precedents=[], schema_failed=True).lane == HALT


def test_alarm_disables_auto_lane():
    s = score(verdict=v(), verifier=v(), precedents=PREC, auto_lane_enabled=False)
    assert s.lane == HUMAN and "auto lane disabled by action-rate alarm" in s.reasons


def test_novelty():
    assert novelty_from_precedents(PREC, "takedown") == 0.0
    assert novelty_from_precedents(PREC, "no_action") == 1.0


def test_alarm_fires_on_rate_jump_only_after_full_window():
    a = ActionRateAlarm()
    for _ in range(99):
        assert not a.observe("takedown")  # window not full yet
    assert a.observe("takedown") and not a.auto_lane_enabled


def test_alarm_quiet_at_baseline():
    a = ActionRateAlarm()
    for i in range(400):
        a.observe("takedown" if i % 4 == 0 else "no_action")
    assert a.auto_lane_enabled
