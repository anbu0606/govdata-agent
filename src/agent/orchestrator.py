"""The ReAct agent loop: Reason -> Act (MCP tool) -> Observe, with safety budgets.

One run = one user question. Each step:
  1. Build a prompt (rules + schema + question + full history).
  2. Ask the LLM. Parse its reply into Thought + Action, or Thought + Final Answer.
  3. Final Answer -> stop.
  4. Action -> loop check -> run the MCP tool -> record the Observation.
     A tool error is fed back as "Error Feedback" so the model can fix itself.
Budgets stop runaway runs:
  - MAX_STEPS  : total steps per question
  - MAX_RETRIES: error observations allowed before giving up (self-correction cap)
  - loop check : the same tool + arguments twice in a row is skipped
"""

import json
import time
import hashlib
import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict, Optional, Tuple

from src.config import settings
from src.agent.state import AgentAction, AgentStep, AgentTrajectory
from src.agent.prompts import build_react_prompt, build_synthesis_prompt
from src.agent.llm_client import BaseLLMClient, REACT_STOP_SEQUENCES, get_llm_client
from src.mcp_server.client import open_mcp_client
from src.database.schema_catalog import SchemaCatalog, catalog

logger = logging.getLogger(__name__)

_THOUGHT_RE = r"Thought\s*:\s*"
_ACTION_RE = r"Action\s*:\s*"
_FINAL_RE = r"Final\s*Answer\s*:\s*"


def _extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    """Return the first complete JSON object in text (ignores anything after it)."""
    start = text.find("{")
    while start != -1:
        try:
            obj, _ = json.JSONDecoder().raw_decode(text[start:])
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
        start = text.find("{", start + 1)
    return None


def parse_react_response(response_text: str) -> Tuple[str, Optional[Dict[str, Any]], Optional[str]]:
    """Parse an LLM reply into (thought, action_dict, final_answer).

    If the model writes an Action AND a Final Answer (usually because it invented
    its own Observation), the Action wins: we only trust answers that come after
    a real tool result.
    """
    import re

    text = response_text.strip()
    action_m = re.search(_ACTION_RE, text, re.IGNORECASE)
    final_m = re.search(_FINAL_RE, text, re.IGNORECASE)

    use_action = action_m is not None and (final_m is None or action_m.start() < final_m.start())

    if not use_action and final_m:
        final_answer = text[final_m.end():].strip()
        before = text[:final_m.start()]
        t = re.search(_THOUGHT_RE + r"(.*)", before, re.IGNORECASE | re.DOTALL)
        thought = t.group(1).strip() if t else "Formulating final answer from the retrieved data."
        return thought, None, final_answer

    before = text[:action_m.start()] if action_m else text
    t = re.search(_THOUGHT_RE + r"(.*)", before, re.IGNORECASE | re.DOTALL)
    thought = t.group(1).strip() if t else "Deciding the next tool action."

    action_dict: Optional[Dict[str, Any]] = None
    if action_m:
        raw_action = text[action_m.end():]
        # Cut off anything the model hallucinated after its action
        raw_action = re.split(r"\n\s*(Observation|Final\s*Answer)\s*:", raw_action, flags=re.IGNORECASE)[0]
        raw_action = re.sub(r"```(?:json)?", "", raw_action)
        action_dict = _extract_json_object(raw_action)
        if action_dict is None:
            logger.warning(f"Failed to parse Action JSON. Raw: {raw_action[:200]}")
    return thought, action_dict, None


def normalise_tool_args(action_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Return the tool arguments, tolerating common format slips.

    The real-model eval (Dec 2026) showed the #1 agent error was not bad SQL but a
    format slip: Flash-Lite often wrote {"tool": "execute_query", "sql_query": "..."}
    with no "arguments" wrapper, wasting a retry. We accept that shape (and the
    synonyms "args", "parameters", "input") instead of failing.
    """
    for key in ("arguments", "args", "parameters", "input"):
        value = action_dict.get(key)
        if isinstance(value, dict):
            return value
    return {k: v for k, v in action_dict.items() if k not in ("tool", "thought", "arguments", "args", "parameters", "input")}


class GovDataAgentOrchestrator:
    """ReAct agent state machine with guardrail-protected MCP tools."""

    def __init__(
        self,
        llm_client: Optional[BaseLLMClient] = None,
        mcp_client: Any = None,
        schema_catalog: SchemaCatalog = catalog,
        max_steps: Optional[int] = None,
        max_retries: Optional[int] = None,
        mcp_transport: Optional[str] = None,
    ):
        self.llm_client = llm_client or get_llm_client()
        self.mcp_client = mcp_client          # None -> opened per run from MCP_TRANSPORT
        self.mcp_transport = mcp_transport
        self.schema_catalog = schema_catalog
        self.max_steps = max_steps or settings.max_steps
        self.max_retries = settings.max_retries if max_retries is None else max_retries

    @asynccontextmanager
    async def _mcp(self) -> AsyncIterator[Any]:
        if self.mcp_client is not None:
            yield self.mcp_client
        else:
            async with open_mcp_client(self.mcp_transport) as client:
                yield client

    def _call_llm(self, trajectory: AgentTrajectory, prompt: str) -> Tuple[str, Dict[str, int]]:
        """One LLM call with token accounting."""
        raw = self.llm_client.generate(prompt, temperature=settings.temperature, stop=REACT_STOP_SEQUENCES)
        usage = dict(getattr(self.llm_client, "last_usage", {}) or {})
        trajectory.llm_calls += 1
        trajectory.prompt_tokens += int(usage.get("prompt_tokens", 0) or 0)
        trajectory.completion_tokens += int(usage.get("completion_tokens", 0) or 0)
        trajectory.thinking_tokens += int(usage.get("thinking_tokens", 0) or 0)
        if usage.get("model"):
            trajectory.model_name = str(usage["model"])
        return raw, usage

    async def run(self, user_query: str, max_steps: Optional[int] = None) -> AgentTrajectory:
        """Answer one question. Never raises for LLM/tool errors: they end up in the trajectory."""
        step_budget = max_steps or self.max_steps
        start_total = time.perf_counter()
        trajectory = AgentTrajectory(user_query=user_query, model_name=getattr(self.llm_client, "model_name", ""))
        schema_context = self.schema_catalog.format_schema_markdown()

        last_tool_hash: Optional[str] = None
        stop_reason = ""

        async with self._mcp() as mcp:
            for step_num in range(1, step_budget + 1):
                step_start = time.perf_counter()
                prompt = build_react_prompt(
                    user_query=user_query,
                    schema_context=schema_context,
                    steps=trajectory.steps,
                    retries_left=max(0, self.max_retries - trajectory.retries_used),
                )

                # 1. LLM inference (a failure here ends the run cleanly)
                try:
                    raw_response, usage = self._call_llm(trajectory, prompt)
                except Exception as exc:
                    logger.error(f"LLM call failed: {exc}")
                    trajectory.final_answer = f"The language model could not be reached: {exc}"
                    stop_reason = "llm_error"
                    break

                thought, action_dict, final_answer = parse_react_response(raw_response)
                tokens = {
                    "llm_prompt_tokens": int(usage.get("prompt_tokens", 0) or 0),
                    "llm_completion_tokens": int(usage.get("completion_tokens", 0) or 0),
                }

                # 2. Final answer -> done
                if final_answer is not None:
                    trajectory.steps.append(AgentStep(
                        step_number=step_num, thought=thought,
                        duration_ms=round((time.perf_counter() - step_start) * 1000, 2), **tokens,
                    ))
                    trajectory.final_answer = final_answer
                    stop_reason = "final_answer"
                    break

                # 3. Unparseable reply -> remind the model of the format
                if not (action_dict and "tool" in action_dict):
                    msg = ('Invalid response format. Reply with Thought + Action: {"tool": ..., "arguments": {...}} '
                           'or Thought + Final Answer: ...')
                    trajectory.steps.append(AgentStep(
                        step_number=step_num, thought=thought, observation=msg, is_error=True,
                        error_message=msg, duration_ms=round((time.perf_counter() - step_start) * 1000, 2), **tokens,
                    ))
                    continue

                tool_name = str(action_dict["tool"])
                tool_args = normalise_tool_args(action_dict)

                # 4. Loop detection: same tool + same arguments as the previous call
                fingerprint = json.dumps(tool_args, sort_keys=True, default=str)
                tool_hash = hashlib.sha256(f"{tool_name}:{fingerprint}".encode()).hexdigest()
                if tool_hash == last_tool_hash:
                    trajectory.loop_detected = True
                    warning = (f"Loop Detected: You called '{tool_name}' with identical arguments twice in a row. "
                               "Do not repeat it. Use the earlier Observation, try a different query, or give your Final Answer.")
                    trajectory.steps.append(AgentStep(
                        step_number=step_num, thought=thought,
                        action=AgentAction(tool_name=tool_name, tool_args=tool_args),
                        observation={"warning": warning}, is_error=True, error_message=warning,
                        duration_ms=round((time.perf_counter() - step_start) * 1000, 2), **tokens,
                    ))
                    continue
                last_tool_hash = tool_hash

                if tool_name == "execute_query" and "sql_query" in tool_args:
                    trajectory.queries_executed.append(str(tool_args["sql_query"]))

                # 5. Run the MCP tool
                try:
                    observation = await mcp.call_tool(tool_name, tool_args)
                except Exception as exc:
                    observation = {"error": f"Tool execution failed: {str(exc)}"}

                is_error = isinstance(observation, dict) and "error" in observation
                error_msg = observation["error"] if is_error else None
                if is_error:
                    trajectory.retries_used += 1
                elif tool_name == "execute_query" and isinstance(observation, dict):
                    trajectory.final_sql = observation.get("sanitized_sql") or tool_args.get("sql_query")
                    trajectory.final_result = {
                        "columns": observation.get("columns", []),
                        "rows": observation.get("rows", []),
                    }

                trajectory.steps.append(AgentStep(
                    step_number=step_num, thought=thought,
                    action=AgentAction(tool_name=tool_name, tool_args=tool_args),
                    observation=observation, is_error=is_error, error_message=error_msg,
                    duration_ms=round((time.perf_counter() - step_start) * 1000, 2), **tokens,
                ))

                # 6. Self-correction cap
                if trajectory.retries_used > self.max_retries:
                    stop_reason = "retry_budget"
                    break
            else:
                stop_reason = "step_budget"

        # 7. Out of budget: ask for an answer from what we already have
        if stop_reason in ("step_budget", "retry_budget"):
            reason = (f"the step budget of {step_budget} steps was used up" if stop_reason == "step_budget"
                      else f"{trajectory.retries_used} tool errors exceeded the retry budget of {self.max_retries}")
            try:
                forced, _ = self._call_llm(trajectory, build_synthesis_prompt(user_query, trajectory.steps, reason))
                _, _, final_ans = parse_react_response(forced)
                trajectory.final_answer = final_ans or forced.strip()
            except Exception:
                trajectory.final_answer = f"Stopped: {reason}. Please rephrase or narrow the question."

        trajectory.stop_reason = stop_reason
        has_data = any(s.action and not s.is_error for s in trajectory.steps)
        trajectory.success = bool(
            trajectory.final_answer
            and stop_reason in ("final_answer", "step_budget")
            and (has_data or stop_reason == "final_answer")
        )
        trajectory.total_duration_ms = round((time.perf_counter() - start_total) * 1000, 2)

        try:
            from src.telemetry.tracer import tracer
            tracer.record_trajectory(trajectory)
        except Exception as exc:
            logger.warning(f"Trace not recorded: {exc}")
        return trajectory
