"""Pydantic v2 data models for Agent Trajectories and State Machine."""

import uuid
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

class AgentAction(BaseModel):
    """Structured representation of a tool call decision made by the agent."""
    tool_name: str = Field(description="Name of the MCP tool to invoke")
    tool_args: Dict[str, Any] = Field(default_factory=dict, description="Arguments dictionary for the tool")

class AgentStep(BaseModel):
    """A single step in the ReAct (Reason + Act + Observe) trajectory."""
    step_number: int = Field(description="Sequential step index (1-based)")
    thought: str = Field(description="Chain-of-thought rationale from the LLM")
    action: Optional[AgentAction] = Field(default=None, description="Tool action executed, or None if final answer")
    observation: Optional[Any] = Field(default=None, description="Observation or result returned by MCP tool")
    is_error: bool = Field(default=False, description="True if tool execution or validation failed")
    error_message: Optional[str] = Field(default=None, description="Details of error for self-correction")
    duration_ms: float = Field(default=0.0, description="Step latency in milliseconds")

class AgentTrajectory(BaseModel):
    """Complete execution trajectory for an analytical user request."""
    session_id: str = Field(default_factory=lambda: str(uuid.uuid4())[:8])
    user_query: str = Field(description="Original user analytical request")
    steps: List[AgentStep] = Field(default_factory=list, description="Sequence of ReAct reasoning steps")
    final_answer: Optional[str] = Field(default=None, description="Final natural language synthesis")
    success: bool = Field(default=False, description="True if successfully synthesized with verified data")
    total_duration_ms: float = Field(default=0.0, description="Total wall-clock duration of the trajectory")
    queries_executed: List[str] = Field(default_factory=list, description="All SQL queries executed during the session")
    loop_detected: bool = Field(default=False, description="True if duplicate tool call cycle was intercepted")
    retries_used: int = Field(default=0, description="Number of self-correction retries triggered")

    @property
    def total_steps(self) -> int:
        return len(self.steps)
