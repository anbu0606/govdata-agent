"""Telemetry data models for tracing agent trajectories, latency, and costs."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

class StepTelemetry(BaseModel):
    """Telemetry recorded for an individual reasoning step."""
    step_number: int
    tool_name: Optional[str] = None
    tool_args: Dict[str, Any] = Field(default_factory=dict)
    duration_ms: float
    is_error: bool = False
    error_message: Optional[str] = None
    estimated_tokens: int = 0

class SessionTrace(BaseModel):
    """Persistent telemetry trace for a complete user analytical session."""
    session_id: str
    user_query: str
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    total_duration_ms: float
    success: bool
    final_answer: Optional[str] = None
    steps_count: int
    retries_count: int
    loop_detected: bool
    queries_executed: List[str] = Field(default_factory=list)
    guardrail_blocks_count: int = 0
    estimated_prompt_tokens: int = 0
    estimated_completion_tokens: int = 0
    estimated_cost_usd: float = 0.0
    steps: List[StepTelemetry] = Field(default_factory=list)

class TelemetrySummary(BaseModel):
    """Aggregate KPI health indicators across all recorded agent sessions."""
    total_sessions: int = 0
    successful_sessions: int = 0
    success_rate_percent: float = 0.0
    total_queries_executed: int = 0
    total_guardrail_blocks: int = 0
    total_retries: int = 0
    loops_intercepted: int = 0
    avg_duration_ms: float = 0.0
    total_estimated_cost_usd: float = 0.0
