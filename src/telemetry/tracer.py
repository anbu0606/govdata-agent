"""Telemetry Tracer for logging agent trajectories, cost accounting, and operational KPIs."""

import json
from pathlib import Path
from typing import Any, List, Optional
from src.config import PROJECT_ROOT
from src.agent.state import AgentTrajectory
from src.telemetry.models import StepTelemetry, SessionTrace, TelemetrySummary

TRACES_DIR = PROJECT_ROOT / "data" / "traces"

class ExecutionTracer:
    """Manages telemetry trace recording, JSON persistence, and KPI aggregation."""

    def __init__(self, traces_dir: Path = TRACES_DIR):
        self.traces_dir = traces_dir
        self.traces_dir.mkdir(parents=True, exist_ok=True)
        self._in_memory_traces: List[SessionTrace] = []

    def _estimate_tokens(self, val: Any) -> int:
        """Heuristic token estimator (average 4 characters per token)."""
        if isinstance(val, int):
            return max(1, val // 4) if val > 0 else 0
        if isinstance(val, str):
            return max(1, len(val) // 4) if val else 0
        return 0

    def record_trajectory(self, trajectory: AgentTrajectory) -> SessionTrace:
        """Transform AgentTrajectory into structured SessionTrace and persist to disk."""
        total_prompt_chars = len(trajectory.user_query) * len(trajectory.steps)
        total_comp_chars = len(trajectory.final_answer or "")
        
        guardrail_blocks = 0
        step_telemetries: List[StepTelemetry] = []

        for step in trajectory.steps:
            tool_name = step.action.tool_name if step.action else None
            tool_args = step.action.tool_args if step.action else {}
            
            # Check if this step was an AST guardrail violation
            if step.is_error and step.error_message and "guardrail violation" in step.error_message.lower():
                guardrail_blocks += 1

            step_chars = len(step.thought) + len(str(step.observation or ""))
            step_tokens = self._estimate_tokens(step_chars)
            total_prompt_chars += step_chars

            step_telemetries.append(
                StepTelemetry(
                    step_number=step.step_number,
                    tool_name=tool_name,
                    tool_args=tool_args,
                    duration_ms=step.duration_ms,
                    is_error=step.is_error,
                    error_message=step.error_message,
                    estimated_tokens=step_tokens
                )
            )

        prompt_tokens = self._estimate_tokens(total_prompt_chars)
        comp_tokens = self._estimate_tokens(total_comp_chars)

        # Gemini 2.0 Flash Pricing: $0.10 / 1M prompt tokens, $0.40 / 1M output tokens
        cost_usd = round(
            (prompt_tokens * 0.00000010) + (comp_tokens * 0.00000040),
            6
        )

        trace = SessionTrace(
            session_id=trajectory.session_id,
            user_query=trajectory.user_query,
            total_duration_ms=trajectory.total_duration_ms,
            success=trajectory.success,
            final_answer=trajectory.final_answer,
            steps_count=len(trajectory.steps),
            retries_count=trajectory.retries_used,
            loop_detected=trajectory.loop_detected,
            queries_executed=trajectory.queries_executed,
            guardrail_blocks_count=guardrail_blocks,
            estimated_prompt_tokens=prompt_tokens,
            estimated_completion_tokens=comp_tokens,
            estimated_cost_usd=cost_usd,
            steps=step_telemetries
        )

        # Append to in-memory history (keep latest 500)
        self._in_memory_traces.append(trace)
        if len(self._in_memory_traces) > 500:
            self._in_memory_traces.pop(0)

        # Persist trace file to disk
        trace_file = self.traces_dir / f"trace_{trace.session_id}.json"
        try:
            with open(trace_file, "w", encoding="utf-8") as f:
                json.dump(trace.model_dump(), f, indent=2)
        except Exception:
            pass # Non-fatal if disk write fails

        return trace

    def get_recent_traces(self, limit: int = 10) -> List[SessionTrace]:
        """Fetch latest session traces."""
        return list(reversed(self._in_memory_traces[-limit:]))

    def get_summary(self) -> TelemetrySummary:
        """Compute aggregate KPIs across all recorded sessions."""
        if not self._in_memory_traces:
            return TelemetrySummary()

        total = len(self._in_memory_traces)
        successful = sum(1 for t in self._in_memory_traces if t.success)
        total_queries = sum(len(t.queries_executed) for t in self._in_memory_traces)
        total_blocks = sum(t.guardrail_blocks_count for t in self._in_memory_traces)
        total_retries = sum(t.retries_count for t in self._in_memory_traces)
        total_loops = sum(1 for t in self._in_memory_traces if t.loop_detected)
        avg_dur = round(sum(t.total_duration_ms for t in self._in_memory_traces) / total, 2)
        total_cost = round(sum(t.estimated_cost_usd for t in self._in_memory_traces), 6)

        return TelemetrySummary(
            total_sessions=total,
            successful_sessions=successful,
            success_rate_percent=round((successful / total) * 100, 1),
            total_queries_executed=total_queries,
            total_guardrail_blocks=total_blocks,
            total_retries=total_retries,
            loops_intercepted=total_loops,
            avg_duration_ms=avg_dur,
            total_estimated_cost_usd=total_cost
        )

# Global tracer instance
tracer = ExecutionTracer()
