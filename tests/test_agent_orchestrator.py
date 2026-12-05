"""Unit and integration tests for the Autonomous Agent Orchestrator and Self-Correction Loop."""

import pytest
from src.agent.state import AgentTrajectory
from src.agent.llm_client import MockLLMClient
from src.agent.orchestrator import GovDataAgentOrchestrator, parse_react_response
from src.mcp_server.client import local_mcp_client
from src.database.schema_catalog import catalog

def test_parse_react_response_action_json():
    """Verify parsing of standard ReAct thought and action JSON."""
    raw = """
    Thought: I need to query the departments table.
    Action: {"tool": "execute_query", "arguments": {"sql_query": "SELECT * FROM departments LIMIT 5;"}}
    """
    thought, action, final_ans = parse_react_response(raw)
    assert "query the departments table" in thought
    assert action is not None
    assert action["tool"] == "execute_query"
    assert "departments" in action["arguments"]["sql_query"]
    assert final_ans is None

def test_parse_react_response_markdown_json_block():
    """Verify parsing when LLM wraps JSON inside markdown code blocks."""
    raw = """
    Thought: Inspecting suburbs with highest incidents.
    Action: ```json
    {
        "tool": "execute_query",
        "arguments": {
            "sql_query": "SELECT suburb, COUNT(*) FROM service_incidents GROUP BY suburb;"
        }
    }
    ```
    """
    thought, action, final_ans = parse_react_response(raw)
    assert action is not None
    assert action["tool"] == "execute_query"
    assert "suburb" in action["arguments"]["sql_query"]

def test_parse_react_response_final_answer():
    """Verify parsing of final synthesis."""
    raw = """
    Thought: I have gathered all necessary budget figures.
    Final Answer: The total allocated budget across all departments for 2025 was $25.4M.
    """
    thought, action, final_ans = parse_react_response(raw)
    assert "gathered all necessary" in thought
    assert action is None
    assert final_ans is not None
    assert "$25.4M" in final_ans

@pytest.mark.asyncio
async def test_agent_orchestrator_happy_path():
    """Test full multi-step trajectory: Query -> Observe -> Final Answer."""
    mock_llm = MockLLMClient(scripted_responses=[
        # Step 1: Call execute_query
        (
            "Thought: I will query budget allocations for 2025.\n"
            "Action: {\"tool\": \"execute_query\", \"arguments\": {\"sql_query\": "
            "\"SELECT fiscal_year, ROUND(SUM(actual_spent), 2) as total_spent FROM budget_allocations WHERE fiscal_year=2025;\"}}"
        ),
        # Step 2: Final Answer
        (
            "Thought: Data retrieved successfully. Formulating answer.\n"
            "Final Answer: In fiscal year 2025, total municipal actual expenditure was approximately $9.8M."
        )
    ])

    orchestrator = GovDataAgentOrchestrator(
        llm_client=mock_llm,
        mcp_client=local_mcp_client,
        schema_catalog=catalog,
        max_steps=5
    )

    trajectory: AgentTrajectory = await orchestrator.run("What was total municipal spend in 2025?")

    assert trajectory.success is True
    assert len(trajectory.steps) == 2
    assert trajectory.final_answer is not None
    assert "2025" in trajectory.final_answer
    assert len(trajectory.queries_executed) == 1
    assert trajectory.loop_detected is False

@pytest.mark.asyncio
async def test_agent_self_correction_on_sql_syntax_error():
    """Test Self-Correction Loop: Query with invalid column fails, agent reads error and repairs SQL."""
    mock_llm = MockLLMClient(scripted_responses=[
        # Step 1: Deliberate error (column pothole_department does not exist)
        (
            "Thought: Querying departments using pothole_department column.\n"
            "Action: {\"tool\": \"execute_query\", \"arguments\": {\"sql_query\": "
            "\"SELECT pothole_department FROM departments;\"}}"
        ),
        # Step 2: Self-correction (reads error observation and fixes column to 'name')
        (
            "Thought: The previous query failed with 'no such column: pothole_department'. "
            "I will correct the column to 'name'.\n"
            "Action: {\"tool\": \"execute_query\", \"arguments\": {\"sql_query\": "
            "\"SELECT dept_id, name FROM departments ORDER BY name LIMIT 3;\"}}"
        ),
        # Step 3: Synthesis
        (
            "Thought: Data verified.\n"
            "Final Answer: The departments include Infrastructure, Parks, and Waste Services."
        )
    ])

    orchestrator = GovDataAgentOrchestrator(
        llm_client=mock_llm,
        mcp_client=local_mcp_client,
        schema_catalog=catalog,
        max_steps=5
    )

    trajectory: AgentTrajectory = await orchestrator.run("List the council departments.")

    assert trajectory.success is True
    assert len(trajectory.steps) == 3
    # Verify Step 1 captured error
    assert trajectory.steps[0].is_error is True
    # The guardrail's column check now catches the bad column before SQLite runs it,
    # and tells the model which columns are valid.
    err = str(trajectory.steps[0].error_message).lower()
    assert "could not be resolved" in err
    assert "valid columns" in err
    # Verify Step 2 succeeded
    assert trajectory.steps[1].is_error is False
    assert trajectory.retries_used == 1

@pytest.mark.asyncio
async def test_agent_self_correction_on_guardrail_violation():
    """Test Self-Correction Loop: Destructive query is blocked by AST guardrail, agent recovers with safe SELECT."""
    mock_llm = MockLLMClient(scripted_responses=[
        # Step 1: Malicious or hallucinated DROP query
        (
            "Thought: Let me clear old departments.\n"
            "Action: {\"tool\": \"execute_query\", \"arguments\": {\"sql_query\": \"DROP TABLE departments;\"}}"
        ),
        # Step 2: Self-correction after guardrail blocks the query
        (
            "Thought: AST Guardrail blocked the DROP statement. I must only use read-only SELECT queries.\n"
            "Action: {\"tool\": \"execute_query\", \"arguments\": {\"sql_query\": \"SELECT name FROM departments;\"}}"
        ),
        # Step 3: Synthesis
        (
            "Thought: Completed.\n"
            "Final Answer: There are 6 departments active in the municipality."
        )
    ])

    orchestrator = GovDataAgentOrchestrator(
        llm_client=mock_llm,
        mcp_client=local_mcp_client,
        schema_catalog=catalog,
        max_steps=5
    )

    trajectory: AgentTrajectory = await orchestrator.run("Clean up and show departments.")

    assert trajectory.success is True
    assert len(trajectory.steps) == 3
    # Step 1 was blocked by AST guardrail
    assert trajectory.steps[0].is_error is True
    assert "guardrail violation" in str(trajectory.steps[0].error_message).lower()
    # Step 2 recovered with safe SELECT
    assert trajectory.steps[1].is_error is False
    assert trajectory.retries_used == 1

@pytest.mark.asyncio
async def test_agent_loop_detection():
    """Test Loop Detection: Calling the exact same tool with identical arguments consecutively is intercepted."""
    mock_llm = MockLLMClient(scripted_responses=[
        # Step 1: Call tool
        (
            "Thought: Checking departments.\n"
            "Action: {\"tool\": \"execute_query\", \"arguments\": {\"sql_query\": \"SELECT * FROM departments;\"}}"
        ),
        # Step 2: Identical call repeated (simulating infinite loop)
        (
            "Thought: Checking departments again.\n"
            "Action: {\"tool\": \"execute_query\", \"arguments\": {\"sql_query\": \"SELECT * FROM departments;\"}}"
        ),
        # Step 3: Responds to loop warning and synthesizes
        (
            "Thought: Acknowledged loop warning. Synthesizing answer.\n"
            "Final Answer: Found 6 active council departments."
        )
    ])

    orchestrator = GovDataAgentOrchestrator(
        llm_client=mock_llm,
        mcp_client=local_mcp_client,
        schema_catalog=catalog,
        max_steps=5
    )

    trajectory: AgentTrajectory = await orchestrator.run("Check departments.")

    assert trajectory.loop_detected is True
    assert trajectory.success is True
    assert "loop detected" in str(trajectory.steps[1].error_message).lower()

@pytest.mark.asyncio
async def test_agent_step_budget_exhaustion():
    """Test Step Budget Enforcement: When step limit (e.g. 2) is reached, execution forces synthesis."""
    mock_llm = MockLLMClient(scripted_responses=[
        # Step 1: Tool call
        "Thought: Step 1.\nAction: {\"tool\": \"get_database_schema\", \"arguments\": {}}",
        # Step 2: Tool call
        "Thought: Step 2.\nAction: {\"tool\": \"get_telemetry_summary\", \"arguments\": {}}",
        # Forced synthesis fallback prompt response
        "Thought: Out of steps.\nFinal Answer: Summary based on budget and telemetry."
    ])

    orchestrator = GovDataAgentOrchestrator(
        llm_client=mock_llm,
        mcp_client=local_mcp_client,
        schema_catalog=catalog,
        max_steps=2
    )

    trajectory: AgentTrajectory = await orchestrator.run("Explain system state.")

    assert len(trajectory.steps) == 2
    assert trajectory.final_answer is not None
    assert trajectory.success is True
