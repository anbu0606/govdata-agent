"""Telemetry data models: what gets saved for every agent run."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class StepTelemetry(BaseModel):
    """Telemetry for one reasoning step."""
    step_number: int
    tool_name: Optional[str] = None
    tool_args: Dict[str, Any] = Field(default_factory=dict)
    duration_ms: float
    is_error: bool = False
    error_message: Optional[str] = None
    prompt_tokens: int = 0
    completion_tokens: int = 0


class SessionTrace(BaseModel):
    """Saved record of one complete agent run (data/traces/trace_<id>.json)."""
    session_id: str
    user_query: str
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    model_name: str = ""
    total_duration_ms: float
    success: bool
    stop_reason: str = ""
    final_answer: Optional[str] = None
    final_sql: Optional[str] = None
    steps_count: int
    retries_count: int
    self_corrected: bool = False
    loop_detected: bool
    queries_executed: List[str] = Field(default_factory=list)
    guardrail_blocks_count: int = 0
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    thinking_tokens: int = 0
    estimated_cost_usd: float = 0.0
    steps: List[StepTelemetry] = Field(default_factory=list)


class TelemetrySummary(BaseModel):
    """Aggregate KPIs across recorded runs."""
    total_sessions: int = 0
    successful_sessions: int = 0
    success_rate_percent: float = 0.0
    total_queries_executed: int = 0
    total_guardrail_blocks: int = 0
    total_retries: int = 0
    self_corrected_sessions: int = 0
    loops_intercepted: int = 0
    avg_duration_ms: float = 0.0
    total_llm_calls: int = 0
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    total_estimated_cost_usd: float = 0.0
