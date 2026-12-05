"""Pydantic v2 data models for agent trajectories (the agent's memory of one run)."""

import uuid
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class AgentAction(BaseModel):
    """A tool call decided by the LLM."""
    tool_name: str = Field(description="Name of the MCP tool to invoke")
    tool_args: Dict[str, Any] = Field(default_factory=dict, description="Arguments for the tool")


class AgentStep(BaseModel):
    """One Reason -> Act -> Observe step."""
    step_number: int = Field(description="Sequential step index (1-based)")
    thought: str = Field(description="The LLM's stated reasoning for this step")
    action: Optional[AgentAction] = Field(default=None, description="Tool call, or None for a final answer")
    observation: Optional[Any] = Field(default=None, description="What the tool returned")
    is_error: bool = Field(default=False, description="True if the tool call or validation failed")
    error_message: Optional[str] = Field(default=None, description="Error text fed back for self-correction")
    duration_ms: float = Field(default=0.0, description="Step latency in milliseconds (LLM + tool)")
    llm_prompt_tokens: int = Field(default=0, description="Real prompt tokens reported by the LLM API")
    llm_completion_tokens: int = Field(default=0, description="Real output tokens reported by the LLM API")


class AgentTrajectory(BaseModel):
    """Everything that happened while answering one question."""
    session_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    user_query: str = Field(description="Original user question")
    steps: List[AgentStep] = Field(default_factory=list)
    final_answer: Optional[str] = Field(default=None)
    success: bool = Field(default=False, description="True if the model answered from real query results")
    stop_reason: str = Field(default="", description="final_answer | step_budget | retry_budget | llm_error")
    total_duration_ms: float = Field(default=0.0)
    queries_executed: List[str] = Field(default_factory=list, description="All SQL the agent tried to run")
    final_sql: Optional[str] = Field(default=None, description="Last SQL that executed successfully")
    final_result: Optional[Dict[str, Any]] = Field(default=None, description="Columns and rows of that SQL")
    loop_detected: bool = Field(default=False)
    retries_used: int = Field(default=0, description="Error observations that triggered a self-correction")
    # LLM accounting (real numbers from the API; zeros for the mock)
    model_name: str = Field(default="")
    llm_calls: int = Field(default=0)
    prompt_tokens: int = Field(default=0)
    completion_tokens: int = Field(default=0)
    thinking_tokens: int = Field(default=0)

    @property
    def total_steps(self) -> int:
        return len(self.steps)

    @property
    def self_corrected(self) -> bool:
        """True if a tool error was followed by a later successful query."""
        first_error = next((s.step_number for s in self.steps if s.is_error and s.action), None)
        if first_error is None:
            return False
        return any(
            s.step_number > first_error and not s.is_error and s.action
            and s.action.tool_name == "execute_query"
            for s in self.steps
        )
