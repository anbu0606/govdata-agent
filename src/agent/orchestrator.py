"""Autonomous ReAct Orchestrator with Self-Correction, Loop Detection, and Step Budgets."""

import re
import json
import time
import hashlib
import logging
from typing import Any, Dict, Optional, Tuple

from src.config import settings
from src.agent.state import AgentAction, AgentStep, AgentTrajectory
from src.agent.prompts import build_react_prompt
from src.agent.llm_client import BaseLLMClient, get_llm_client
from src.mcp_server.client import LocalMCPClient, local_mcp_client
from src.database.schema_catalog import SchemaCatalog, catalog

logger = logging.getLogger(__name__)

def parse_react_response(response_text: str) -> Tuple[str, Optional[Dict[str, Any]], Optional[str]]:
    """Parse ReAct text into (thought, action_dict, final_answer).
    
    Resiliently handles:
    - Thought: ...
    - Action: {"tool": "...", "arguments": {...}} (with or without markdown code blocks)
    - Final Answer: ...
    """
    text = response_text.strip()
    thought = ""
    action_dict: Optional[Dict[str, Any]] = None
    final_answer: Optional[str] = None

    # Check for Final Answer first
    final_match = re.search(r"Final\s*Answer\s*:\s*(.*)", text, re.IGNORECASE | re.DOTALL)
    if final_match:
        final_answer = final_match.group(1).strip()
        # Extract preceding thought if present
        thought_match = re.search(r"Thought\s*:\s*(.*?)(?=Final\s*Answer|$)", text, re.IGNORECASE | re.DOTALL)
        if thought_match:
            thought = thought_match.group(1).strip()
        else:
            thought = "Formulating final analytical synthesis based on retrieved evidence."
        return thought, None, final_answer

    # Extract Thought
    thought_match = re.search(r"Thought\s*:\s*(.*?)(?=Action\s*:|$)", text, re.IGNORECASE | re.DOTALL)
    if thought_match:
        thought = thought_match.group(1).strip()
    else:
        thought = "Analyzing data requirements and determining next operational tool action."

    # Extract Action
    action_match = re.search(r"Action\s*:\s*(.*)", text, re.IGNORECASE | re.DOTALL)
    if action_match:
        raw_action = action_match.group(1).strip()
        # Strip markdown ```json code blocks if present
        cleaned_action = re.sub(r"^```(?:json)?\s*", "", raw_action, flags=re.MULTILINE)
        cleaned_action = re.sub(r"\s*```$", "", cleaned_action, flags=re.MULTILINE).strip()

        # Find first { and matching }
        start_idx = cleaned_action.find("{")
        end_idx = cleaned_action.rfind("}")
        if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
            json_str = cleaned_action[start_idx:end_idx + 1]
            try:
                action_dict = json.loads(json_str)
            except json.JSONDecodeError as exc:
                logger.warning(f"Failed to parse Action JSON: {exc}. Raw: {json_str}")

    return thought, action_dict, final_answer

class GovDataAgentOrchestrator:
    """Enterprise ReAct agent state machine with deterministic guardrail integration."""

    def __init__(
        self,
        llm_client: Optional[BaseLLMClient] = None,
        mcp_client: LocalMCPClient = local_mcp_client,
        schema_catalog: SchemaCatalog = catalog,
        max_steps: Optional[int] = None,
        max_retries: Optional[int] = None
    ):
        self.llm_client = llm_client or get_llm_client()
        self.mcp_client = mcp_client
        self.schema_catalog = schema_catalog
        self.max_steps = max_steps or settings.max_steps
        self.max_retries = max_retries or settings.max_retries

    async def run(self, user_query: str) -> AgentTrajectory:
        """Execute the autonomous analytical trajectory."""
        start_total = time.perf_counter()
        trajectory = AgentTrajectory(user_query=user_query)
        schema_context = self.schema_catalog.format_schema_markdown()

        last_tool_hash: Optional[str] = None
        consecutive_repeats = 0

        for step_num in range(1, self.max_steps + 1):
            step_start = time.perf_counter()

            # 1. Build prompt with history
            prompt = build_react_prompt(
                user_query=user_query,
                schema_context=schema_context,
                steps=trajectory.steps
            )

            # 2. LLM Inference
            raw_response = self.llm_client.generate(prompt)
            thought, action_dict, final_answer = parse_react_response(raw_response)

            # 3. Check for Final Answer termination
            if final_answer is not None:
                step_dur = round((time.perf_counter() - step_start) * 1000, 2)
                trajectory.steps.append(
                    AgentStep(
                        step_number=step_num,
                        thought=thought,
                        action=None,
                        observation=None,
                        duration_ms=step_dur
                    )
                )
                trajectory.final_answer = final_answer
                trajectory.success = True
                break

            # 4. Handle Tool Action
            if action_dict and "tool" in action_dict:
                tool_name = action_dict["tool"]
                tool_args = action_dict.get("arguments", {})

                # Compute tool hash for loop detection
                arg_fingerprint = json.dumps(tool_args, sort_keys=True, default=str)
                tool_hash = hashlib.sha256(f"{tool_name}:{arg_fingerprint}".encode()).hexdigest()

                # Loop Detection Guardrail
                if tool_hash == last_tool_hash:
                    consecutive_repeats += 1
                    if consecutive_repeats >= 1:
                        trajectory.loop_detected = True
                        step_dur = round((time.perf_counter() - step_start) * 1000, 2)
                        loop_warning = (
                            f"Loop Detected: You invoked tool '{tool_name}' with identical arguments "
                            "consecutively. Do not repeat this call. Please formulate your Final Answer "
                            "or execute an alternative query."
                        )
                        trajectory.steps.append(
                            AgentStep(
                                step_number=step_num,
                                thought=thought,
                                action=AgentAction(tool_name=tool_name, tool_args=tool_args),
                                observation={"warning": loop_warning},
                                is_error=True,
                                error_message=loop_warning,
                                duration_ms=step_dur
                            )
                        )
                        continue
                else:
                    consecutive_repeats = 0
                    last_tool_hash = tool_hash

                # Track executed queries
                if tool_name == "execute_query" and "sql_query" in tool_args:
                    trajectory.queries_executed.append(tool_args["sql_query"])

                # Execute MCP tool
                try:
                    observation = await self.mcp_client.call_tool(tool_name, tool_args)
                except Exception as exc:
                    observation = {"error": f"Tool execution crashed: {str(exc)}"}

                step_dur = round((time.perf_counter() - step_start) * 1000, 2)

                # Check for error / self-correction triggers
                is_error = False
                error_msg = None
                if isinstance(observation, dict) and "error" in observation:
                    is_error = True
                    error_msg = observation["error"]
                    trajectory.retries_used += 1

                trajectory.steps.append(
                    AgentStep(
                        step_number=step_num,
                        thought=thought,
                        action=AgentAction(tool_name=tool_name, tool_args=tool_args),
                        observation=observation,
                        is_error=is_error,
                        error_message=error_msg,
                        duration_ms=step_dur
                    )
                )
            else:
                # LLM failed to emit valid Action or Final Answer format
                step_dur = round((time.perf_counter() - step_start) * 1000, 2)
                fallback_msg = "Invalid response format. Please output either Action: {\"tool\": ..., \"arguments\": ...} or Final Answer: ..."
                trajectory.steps.append(
                    AgentStep(
                        step_number=step_num,
                        thought=thought,
                        action=None,
                        observation=fallback_msg,
                        is_error=True,
                        error_message=fallback_msg,
                        duration_ms=step_dur
                    )
                )

        # 5. Handle step budget exhaustion
        if trajectory.final_answer is None:
            # Force final answer synthesis from existing evidence
            synthesis_prompt = (
                f"You have reached the maximum step limit ({self.max_steps}). "
                f"Synthesize your Final Answer now for: {user_query}\n"
                f"Trajectory History:\n{trajectory.steps}"
            )
            try:
                forced_resp = self.llm_client.generate(synthesis_prompt)
                _, _, final_ans = parse_react_response(forced_resp)
                trajectory.final_answer = final_ans or forced_resp.strip()
                trajectory.success = bool(trajectory.final_answer and len(trajectory.steps) > 0)
            except Exception as exc:
                trajectory.final_answer = (
                    f"Analytical query execution reached step budget limit ({self.max_steps} steps). "
                    f"Please refine your query."
                )
                trajectory.success = False

        trajectory.total_duration_ms = round((time.perf_counter() - start_total) * 1000, 2)
        try:
            from src.telemetry.tracer import tracer
            tracer.record_trajectory(trajectory)
        except Exception:
            pass
        return trajectory
