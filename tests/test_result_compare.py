"""Execution-accuracy comparison used by the agent eval."""

from src.telemetry.result_compare import compare_results, values_equal


def res(cols, *rows):
    return {"columns": cols, "rows": [dict(zip(cols, r)) for r in rows]}


def test_same_value_different_alias_is_strict_match():
    assert compare_results(res(["n"], (23,)), res(["count"], (23,))) == {"strict": True, "relaxed": True}


def test_rounding_tolerance():
    assert values_equal(1234567.891, 1234567.89)
    assert compare_results(res(["s"], (160.004,)), res(["avg"], (160.0,)))["strict"]


def test_order_and_extra_columns_ignored():
    pred = res(["name", "n", "extra"], ("B", 2, "x"), ("A", 1, "y"))
    truth = res(["name", "n"], ("A", 1), ("B", 2))
    assert compare_results(pred, truth)["strict"]


def test_wrong_number_fails():
    assert compare_results(res(["n"], (22,)), res(["n"], (23,))) == {"strict": False, "relaxed": False}


def test_top1_relaxed_when_agent_returns_full_ranking():
    truth = res(["dept_id", "budget"], ("DEP-ENG", 900.0))
    pred = res(["dept_id", "budget"], ("DEP-ENG", 900.0), ("DEP-ENV", 800.0))
    out = compare_results(pred, truth)
    assert out["strict"] is False and out["relaxed"] is True


def test_missing_result_fails():
    assert compare_results(None, res(["n"], (1,))) == {"strict": False, "relaxed": False}


def test_rounded_ground_truth_accepts_more_precise_agent_value():
    # truth ROUND(AVG(x), 1) = 3.4; agent returned the unrounded 3.4286
    assert compare_results(res(["a"], (3.4285714,)), res(["avg"], (3.4,)))["strict"]
    assert not compare_results(res(["a"], (3.5,)), res(["avg"], (3.4,)))["strict"]


def test_top1_relaxed_matches_on_any_value_of_answer_row():
    truth = res(["dept_id", "budget"], ("DEP-ENG", 2562447.45))
    pred = res(["name", "budget"], ("Infrastructure & Civil Engineering", 2562447.45))
    out = compare_results(pred, truth)
    assert out["strict"] is False and out["relaxed"] is True
