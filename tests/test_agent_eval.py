"""The end-to-end eval harness, exercised with the mock LLM (the harness, not the model)."""

import pytest
from src.agent.llm_client import MockLLMClient
from src.telemetry.agent_eval import SeededFirstActionLLM, run_case, summarise


@pytest.mark.asyncio
async def test_seeded_wrapper_forces_flawed_first_action():
    inner = MockLLMClient(["Thought: inner reply"])
    seeded = SeededFirstActionLLM(inner, "SELECT dept_title FROM departments")
    assert "dept_title" in seeded.generate("p1")
    assert seeded.generate("p2") == "Thought: inner reply"


@pytest.mark.asyncio
async def test_recovery_case_scored_as_recovered():
    case = {"id": "RECOVERY-001", "category": "self_correction", "question": "List the names of all council departments.",
            "flawed_sql": "SELECT dept_title FROM departments;", "repaired_sql": "SELECT name FROM departments;"}
    llm = MockLLMClient([
        'Thought: the column is name.\nAction: {"tool": "execute_query", "arguments": {"sql_query": "SELECT name FROM departments"}}',
        "Thought: done.\nFinal Answer: listed",
    ])
    r = await run_case(case, llm, transport=None)
    assert r["recovered"] is True and r["strict_match"] is True and r["retries_used"] == 1


@pytest.mark.asyncio
async def test_analytical_case_scored_against_ground_truth():
    case = {"id": "BENCH-001", "category": "analytical_accuracy", "question": "How many departments?",
            "ground_truth_sql": "SELECT COUNT(*) AS total_depts FROM departments;"}
    llm = MockLLMClient([
        'Thought: count.\nAction: {"tool": "execute_query", "arguments": {"sql_query": "SELECT COUNT(dept_id) AS n FROM departments"}}',
        "Thought: done.\nFinal Answer: 6",
    ])
    r = await run_case(case, llm, transport=None)
    assert r["strict_match"] is True
    s = summarise([r], "mock")
    assert s["analytical_strict"] == 1 and s["analytical_total"] == 1
