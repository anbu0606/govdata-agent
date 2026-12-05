"""Records every agent run as a JSON trace and aggregates KPIs.

Token counts come from the LLM API's usage metadata (real numbers). Cost is
tokens x the prices in PRICE_INPUT_PER_M / PRICE_OUTPUT_PER_M, which are 0 on
the free tier; set them to see what the same traffic would cost on a paid tier.
"""

import json
import logging
from pathlib import Path
from typing import List, Optional

from src.config import settings
from src.agent.state import AgentTrajectory
from src.telemetry.models import StepTelemetry, SessionTrace, TelemetrySummary

logger = logging.getLogger(__name__)

# Errors that mean "the guardrail stopped something unsafe" (not just a typo'd column)
SECURITY_VIOLATIONS = {
    "DisallowedStatementError", "UnauthorizedTableError", "MultiStatementError", "BlockedColumnError",
}


def _is_security_block(step) -> bool:
    obs = step.observation if isinstance(step.observation, dict) else {}
    if obs.get("violation_type"):
        return obs["violation_type"] in SECURITY_VIOLATIONS
    msg = (step.error_message or "").lower()
    return "guardrail violation" in msg and "could not be resolved" not in msg and "unknown column" not in msg


class ExecutionTracer:
    """Persists traces to disk and keeps the latest 500 in memory."""

    def __init__(self, traces_dir: Optional[Path] = None, load_existing: bool = False):
        self.traces_dir = Path(traces_dir or settings.traces_dir)
        self.traces_dir.mkdir(parents=True, exist_ok=True)
        self._in_memory_traces: List[SessionTrace] = []
        if load_existing:
            self._load_from_disk()

    def _load_from_disk(self) -> None:
        files = sorted(self.traces_dir.glob("trace_*.json"), key=lambda p: p.stat().st_mtime)[-500:]
        for f in files:
            try:
                self._in_memory_traces.append(SessionTrace.model_validate_json(f.read_text(encoding="utf-8")))
            except Exception:
                continue  # old-format traces are skipped

    def record_trajectory(self, trajectory: AgentTrajectory) -> SessionTrace:
        step_telemetries = [
            StepTelemetry(
                step_number=s.step_number,
                tool_name=s.action.tool_name if s.action else None,
                tool_args=s.action.tool_args if s.action else {},
                duration_ms=s.duration_ms,
                is_error=s.is_error,
                error_message=s.error_message,
                prompt_tokens=s.llm_prompt_tokens,
                completion_tokens=s.llm_completion_tokens,
            )
            for s in trajectory.steps
        ]
        guardrail_blocks = sum(1 for s in trajectory.steps if s.is_error and _is_security_block(s))

        # Thinking tokens are billed as output tokens on Gemini.
        output_tokens = trajectory.completion_tokens + trajectory.thinking_tokens
        cost_usd = round(
            trajectory.prompt_tokens / 1e6 * settings.price_input_per_m
            + output_tokens / 1e6 * settings.price_output_per_m,
            6,
        )

        trace = SessionTrace(
            session_id=trajectory.session_id,
            user_query=trajectory.user_query,
            model_name=trajectory.model_name,
            total_duration_ms=trajectory.total_duration_ms,
            success=trajectory.success,
            stop_reason=trajectory.stop_reason,
            final_answer=trajectory.final_answer,
            final_sql=trajectory.final_sql,
            steps_count=len(trajectory.steps),
            retries_count=trajectory.retries_used,
            self_corrected=trajectory.self_corrected,
            loop_detected=trajectory.loop_detected,
            queries_executed=trajectory.queries_executed,
            guardrail_blocks_count=guardrail_blocks,
            llm_calls=trajectory.llm_calls,
            prompt_tokens=trajectory.prompt_tokens,
            completion_tokens=trajectory.completion_tokens,
            thinking_tokens=trajectory.thinking_tokens,
            estimated_cost_usd=cost_usd,
            steps=step_telemetries,
        )

        self._in_memory_traces.append(trace)
        if len(self._in_memory_traces) > 500:
            self._in_memory_traces.pop(0)

        try:
            (self.traces_dir / f"trace_{trace.session_id}.json").write_text(
                json.dumps(trace.model_dump(), indent=2), encoding="utf-8"
            )
        except Exception as exc:
            logger.warning(f"Could not write trace file: {exc}")
        return trace

    def get_recent_traces(self, limit: int = 10) -> List[SessionTrace]:
        return list(reversed(self._in_memory_traces[-limit:]))

    def get_summary(self) -> TelemetrySummary:
        traces = self._in_memory_traces
        if not traces:
            return TelemetrySummary()
        total = len(traces)
        successful = sum(1 for t in traces if t.success)
        return TelemetrySummary(
            total_sessions=total,
            successful_sessions=successful,
            success_rate_percent=round(successful / total * 100, 1),
            total_queries_executed=sum(len(t.queries_executed) for t in traces),
            total_guardrail_blocks=sum(t.guardrail_blocks_count for t in traces),
            total_retries=sum(t.retries_count for t in traces),
            self_corrected_sessions=sum(1 for t in traces if t.self_corrected),
            loops_intercepted=sum(1 for t in traces if t.loop_detected),
            avg_duration_ms=round(sum(t.total_duration_ms for t in traces) / total, 2),
            total_llm_calls=sum(t.llm_calls for t in traces),
            total_prompt_tokens=sum(t.prompt_tokens for t in traces),
            total_completion_tokens=sum(t.completion_tokens for t in traces),
            total_estimated_cost_usd=round(sum(t.estimated_cost_usd for t in traces), 6),
        )


tracer = ExecutionTracer(load_existing=True)
