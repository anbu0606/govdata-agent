"""Unit tests for Telemetry Tracer and Session Logging."""

import pytest
from src.agent.state import AgentAction, AgentStep, AgentTrajectory
from src.telemetry.tracer import ExecutionTracer

def test_tracer_records_trajectory_and_computes_kpis(tmp_path):
    """Verify tracer records steps, estimates tokens, calculates costs, and aggregates KPIs."""
    test_tracer = ExecutionTracer(traces_dir=tmp_path)

    # Construct mock trajectory
    traj = AgentTrajectory(
        session_id="test_sess_01",
        user_query="How much was spent on drainage in 2025?",
        steps=[
            AgentStep(
                step_number=1,
                thought="Querying budget allocations for drainage.",
                action=AgentAction(
                    tool_name="execute_query",
                    tool_args={"sql_query": "SELECT * FROM budget_allocations WHERE dept_id='DEP-DRN';"}
                ),
                observation={"row_count": 4, "rows": []},
                duration_ms=12.5
            )
        ],
        final_answer="The drainage department spent $1.8M in 2025.",
        success=True,
        total_duration_ms=45.2,
        queries_executed=["SELECT * FROM budget_allocations WHERE dept_id='DEP-DRN';"]
    )

    trace = test_tracer.record_trajectory(traj)

    assert trace.session_id == "test_sess_01"
    assert trace.success is True
    assert trace.steps_count == 1
    assert trace.prompt_tokens == 0          # no LLM tokens on a hand-built trajectory
    assert trace.estimated_cost_usd == 0.0   # free tier: prices default to 0

    # Verify summary KPIs
    summary = test_tracer.get_summary()
    assert summary.total_sessions == 1
    assert summary.successful_sessions == 1
    assert summary.success_rate_percent == 100.0
    assert summary.total_queries_executed == 1
    assert summary.avg_duration_ms == 45.2

def test_tracer_identifies_guardrail_blocks(tmp_path):
    """Verify tracer counts guardrail blocks properly."""
    test_tracer = ExecutionTracer(traces_dir=tmp_path)

    traj = AgentTrajectory(
        session_id="test_sess_blocked",
        user_query="DROP TABLE departments;",
        steps=[
            AgentStep(
                step_number=1,
                thought="Attempting to drop table.",
                action=AgentAction(tool_name="execute_query", tool_args={"sql_query": "DROP TABLE departments;"}),
                observation={"error": "Guardrail Violation: Prohibited operation"},
                is_error=True,
                error_message="Guardrail Violation: Prohibited operation",
                duration_ms=2.1
            )
        ],
        final_answer="Action was blocked by security policies.",
        success=False,
        total_duration_ms=15.0
    )

    trace = test_tracer.record_trajectory(traj)
    assert trace.guardrail_blocks_count == 1

    summary = test_tracer.get_summary()
    assert summary.total_guardrail_blocks == 1
    assert summary.success_rate_percent == 0.0
