import limits


def test_first_request_allowed():
    assert limits.decide(total_runs=1, user_runs=1, global_cap=8, per_user_cap=1) is None


def test_second_request_for_same_user_refused():
    assert limits.decide(total_runs=2, user_runs=2, global_cap=8, per_user_cap=1) == "user_cap"


def test_other_user_still_allowed():
    assert limits.decide(total_runs=2, user_runs=1, global_cap=8, per_user_cap=1) is None


def test_global_cap():
    assert limits.decide(total_runs=9, user_runs=1, global_cap=8, per_user_cap=1) == "global_cap"


def test_run_name():
    assert limits.run_name(8131077241) == "media-8131077241"


def test_part_plan_single():
    assert limits.part_plan(10 * 1024 * 1024, 600)["mode"] == "single"


def test_part_plan_parts():
    plan = limits.part_plan(300 * 1024 * 1024, 3600)
    assert plan["mode"] == "parts"
    assert 1 < plan["parts"] <= limits.MAX_PARTS
    assert plan["segment"] >= 60


def test_part_plan_too_big():
    assert limits.part_plan(900 * 1024 * 1024, 3600)["mode"] == "too_big"
