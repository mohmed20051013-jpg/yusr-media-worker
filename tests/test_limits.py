import limits


def test_first_run_allowed():
    assert limits.global_ok(total_runs=1, cap=8)


def test_cap_reached():
    assert limits.global_ok(total_runs=8, cap=8)
    assert not limits.global_ok(total_runs=9, cap=8)


def test_part_plan_single():
    assert limits.part_plan(10 * 1024 * 1024, 600)["mode"] == "single"


def test_part_plan_parts():
    plan = limits.part_plan(300 * 1024 * 1024, 3600)
    assert plan["mode"] == "parts"
    assert 1 < plan["parts"] <= limits.MAX_PARTS
    assert plan["segment"] >= 60


def test_part_plan_too_big():
    # a two-hour-sized file: more parts than anyone would accept
    assert limits.part_plan(3 * 1024 * 1024 * 1024, 7200)["mode"] == "too_big"
