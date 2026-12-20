import limits


def test_new_day_resets():
    state = limits.normalize_state({"date": "2026-12-19", "total": 5, "users": {"1": 3}},
                                   "2026-12-20")
    assert state == {"date": "2026-12-20", "total": 0, "users": {}}


def test_per_user_cap():
    state = limits.normalize_state({}, "2026-12-20")
    state, refusal = limits.check_and_count(state, 42, global_cap=8, per_user_cap=1)
    assert refusal is None
    state, refusal = limits.check_and_count(state, 42, global_cap=8, per_user_cap=1)
    assert refusal == "user_cap"
    assert state["total"] == 1


def test_global_cap():
    state = limits.normalize_state({"date": "2026-12-20", "total": 8, "users": {}}, "2026-12-20")
    _, refusal = limits.check_and_count(state, 7, global_cap=8, per_user_cap=1)
    assert refusal == "global_cap"


def test_part_plan_single():
    assert limits.part_plan(10 * 1024 * 1024, 600)["mode"] == "single"


def test_part_plan_parts():
    # a 1 hour file of 300 MB: ~0.67 Mbit/s, parts must stay under the ceiling
    plan = limits.part_plan(300 * 1024 * 1024, 3600)
    assert plan["mode"] == "parts"
    assert plan["parts"] >= 6
    assert plan["parts"] <= limits.MAX_PARTS
    assert plan["segment"] * 1.0 > 0


def test_part_plan_too_big():
    plan = limits.part_plan(900 * 1024 * 1024, 3600)
    assert plan["mode"] == "too_big"
