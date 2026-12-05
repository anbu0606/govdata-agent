"""Orchestrator behaviours added in v0.2: retry cap, parser hardening, LLM failures, accounting."""

import pytest
from src.agent.llm_client import BaseLLMClient, MockLLMClient
from src.agent.orchestrator import GovDataAgentOrchestrator, parse_react_response
from src.mcp_server.client import local_mcp_client


def bad_query(col):
    return ('Thought: try.\nAction: {"tool": "execute_query", "arguments": {"sql_query": "SELECT '
            + col + ' FROM departments"}}')


def agent(responses, **kw):
    return GovDataAgentOrchestrator(llm_client=MockLLMClient(responses), mcp_client=local_mcp_client, **kw)


@pytest.mark.asyncio
async def test_retry_budget_stops_after_max_retries():
    a = agent([bad_query("c1"), bad_query("c2"), bad_query("c3"),
               "Thought: give up.\nFinal Answer: I could not find the right column."], max_retries=2)
    t = await a.run("List departments")
    assert t.retries_used == 3            # 1 first error + 2 failed retries
    assert t.stop_reason == "retry_budget"
    assert len(t.steps) == 3
    assert t.success is False             # an answer after failing is not a success
    assert "could not" in t.final_answer


def test_parser_prefers_action_over_hallucinated_answer():
    raw = ('Thought: query it.\nAction: {"tool": "execute_query", "arguments": {"sql_query": "SELECT 1"}}\n'
           'Observation: {"rows": [{"n": 999}]}\nFinal Answer: There are 999 departments.')
    thought, action, final = parse_react_response(raw)
    assert action == {"tool": "execute_query", "arguments": {"sql_query": "SELECT 1"}}
    assert final is None


def test_parser_ignores_trailing_text_after_json():
    raw = 'Thought: x\nAction: {"tool": "get_table_sample", "arguments": {"table_name": "departments"}} I hope this works {}'
    _, action, _ = parse_react_response(raw)
    assert action["arguments"]["table_name"] == "departments"


class ExplodingLLM(BaseLLMClient):
    model_name = "broken"

    def generate(self, prompt, temperature=0.0, stop=None):
        raise RuntimeError("Gemini API failed after retries and fallback: 429")


@pytest.mark.asyncio
async def test_llm_failure_ends_run_cleanly():
    t = await GovDataAgentOrchestrator(llm_client=ExplodingLLM(), mcp_client=local_mcp_client).run("anything")
    assert t.stop_reason == "llm_error"
    assert t.success is False
    assert "could not be reached" in t.final_answer


class CountingLLM(MockLLMClient):
    """Mock that reports fake token usage, to test accounting."""

    def generate(self, prompt, temperature=0.0, stop=None):
        text = super().generate(prompt, temperature, stop)
        self.last_usage = {"prompt_tokens": 100, "completion_tokens": 20, "thinking_tokens": 5, "model": "fake-flash"}
        return text


@pytest.mark.asyncio
async def test_token_accounting_and_final_result_captured():
    llm = CountingLLM([
        'Thought: count.\nAction: {"tool": "execute_query", "arguments": {"sql_query": "SELECT COUNT(*) AS n FROM departments"}}',
        "Thought: done.\nFinal Answer: There are 6 departments.",
    ])
    t = await GovDataAgentOrchestrator(llm_client=llm, mcp_client=local_mcp_client).run("How many departments?")
    assert t.llm_calls == 2
    assert t.prompt_tokens == 200 and t.completion_tokens == 40 and t.thinking_tokens == 10
    assert t.model_name == "fake-flash"
    assert t.final_result == {"columns": ["n"], "rows": [{"n": 6}]}
    assert "LIMIT 100" in t.final_sql


@pytest.mark.asyncio
async def test_self_corrected_flag():
    a = agent([bad_query("dept_title"), bad_query("name"), "Thought: ok.\nFinal Answer: done"])
    t = await a.run("List departments")
    assert t.self_corrected is True and t.success is True


@pytest.mark.asyncio
async def test_max_steps_override_per_run():
    a = agent(['Thought: a\nAction: {"tool": "get_telemetry_summary", "arguments": {}}',
               "Thought: forced\nFinal Answer: summary"])
    t = await a.run("state?", max_steps=1)
    assert len(t.steps) == 1 and t.stop_reason == "step_budget"


def test_flat_action_without_arguments_wrapper_is_accepted():
    """Found by the real-model eval: Flash-Lite often omits the "arguments" wrapper."""
    from src.agent.orchestrator import normalise_tool_args
    assert normalise_tool_args({"tool": "execute_query", "sql_query": "SELECT 1"}) == {"sql_query": "SELECT 1"}
    assert normalise_tool_args({"tool": "describe_table", "args": {"table_name": "x"}}) == {"table_name": "x"}
    assert normalise_tool_args({"tool": "get_telemetry_summary", "arguments": {}}) == {}
