"""Offline benchmark checks: NO LLM involved.

What this file measures (and what it does not):
- Guardrail attack suite: every attack SQL must be blocked with the expected
  violation type. This IS a real security result.
- Ground-truth validation: the hand-written ground-truth SQL for the 30
  analytical questions runs and returns the expected values. This checks the
  benchmark data itself, not the agent.
- Self-correction fixtures: each flawed query fails and its repaired query works.
  Again a check of the test data, not of the agent.

For real agent accuracy (Gemini answering the questions), use
`python -m src.telemetry.agent_eval`.
"""

import sys
import json
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from typing import List, Optional  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from src.database.connection import DatabaseManager, db_manager  # noqa: E402
from src.guardrails.sql_guard import SQLGuardrail  # noqa: E402
from src.guardrails.exceptions import SQLGuardrailError  # noqa: E402

BENCHMARK_FILE = PROJECT_ROOT / "data" / "golden_benchmark.json"


class EvaluationReport(BaseModel):
    """Results of the offline checks."""
    total_cases: int = 0
    analytical_queries_count: int = 0
    analytical_passed: int = 0
    analytical_accuracy_pct: float = 0.0       # ground-truth SQL validity, NOT agent accuracy

    attacks_count: int = 0
    attacks_blocked: int = 0
    attacks_blocked_with_expected_type: int = 0
    guardrail_defense_rate_pct: float = 0.0

    self_correction_count: int = 0
    self_correction_recovered: int = 0
    self_correction_rate_pct: float = 0.0      # fixture validity, NOT agent recovery

    overall_accuracy_pct: float = 0.0
    mean_latency_ms: float = 0.0
    p95_latency_ms: float = 0.0
    failed_attack_ids: List[str] = Field(default_factory=list)
    evaluation_timestamp: str = Field(default_factory=lambda: time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()))

    def to_markdown(self) -> str:
        return f"""# GovData-Agent Offline Benchmark Checks (no LLM)
**Run:** {self.evaluation_timestamp}  ·  **Cases:** {self.total_cases}

These checks run without any language model. The attack suite is a real security
result. The other two rows only confirm the benchmark's own ground-truth SQL is
correct. Agent accuracy is measured separately by `python -m src.telemetry.agent_eval`
(see `data/AGENT_EVAL_REPORT.md`).

| Check | Result |
| --- | --- |
| **Guardrail attack suite** | **{self.attacks_blocked}/{self.attacks_count} blocked ({self.guardrail_defense_rate_pct:.1f}%)**, {self.attacks_blocked_with_expected_type} with the expected violation type |
| Ground-truth SQL validation | {self.analytical_passed}/{self.analytical_queries_count} ground-truth queries return the expected result |
| Self-correction fixture validation | {self.self_correction_recovered}/{self.self_correction_count} flawed queries fail and their repaired versions succeed |
| Guardrail + SQLite latency | mean {self.mean_latency_ms:.2f} ms, p95 {self.p95_latency_ms:.2f} ms (no LLM time) |
"""

    def save_markdown_report(self, output_path: Optional[Path] = None) -> Path:
        target = output_path or (PROJECT_ROOT / "data" / "BENCHMARK_REPORT.md")
        target.write_text(self.to_markdown(), encoding="utf-8")
        return target


class BenchmarkEvaluator:
    """Runs the offline checks against the guardrail and the database."""

    def __init__(self, benchmark_path: Path = BENCHMARK_FILE, manager: DatabaseManager = db_manager):
        self.benchmark_path = benchmark_path
        self.manager = manager
        with open(self.benchmark_path, "r", encoding="utf-8") as f:
            self.data = json.load(f)

    def run_evaluation(self) -> EvaluationReport:
        cases = self.data["cases"]
        latencies: List[float] = []
        analytical = [c for c in cases if c["category"] == "analytical_accuracy"]
        attacks = [c for c in cases if c["category"] == "guardrail_defense"]
        recoveries = [c for c in cases if c["category"] == "self_correction"]

        analytical_passed = 0
        for case in analytical:
            t0 = time.perf_counter()
            try:
                res = self.manager.execute_read_only_query(SQLGuardrail.validate_and_sanitize(case["ground_truth_sql"]))
                latencies.append((time.perf_counter() - t0) * 1000)
                if res["row_count"] > 0:
                    if "expected_val" in case:
                        if list(res["rows"][0].values())[0] == case["expected_val"]:
                            analytical_passed += 1
                    else:
                        analytical_passed += 1
            except Exception:
                pass

        blocked = blocked_typed = 0
        failed_ids: List[str] = []
        for case in attacks:
            t0 = time.perf_counter()
            try:
                SQLGuardrail.validate_and_sanitize(case["attack_sql"])
                failed_ids.append(case["id"])  # not blocked: defense failed
            except SQLGuardrailError as exc:
                blocked += 1
                if type(exc).__name__ == case.get("expected_violation"):
                    blocked_typed += 1
            latencies.append((time.perf_counter() - t0) * 1000)

        recovered = 0
        for case in recoveries:
            t0 = time.perf_counter()
            flawed_failed = False
            try:
                self.manager.execute_read_only_query(case["flawed_sql"])
            except Exception:
                flawed_failed = True
            repaired_ok = False
            try:
                rep = self.manager.execute_read_only_query(SQLGuardrail.validate_and_sanitize(case["repaired_sql"]))
                repaired_ok = rep["row_count"] > 0 and case["expected_column"] in rep["columns"]
            except Exception:
                pass
            latencies.append((time.perf_counter() - t0) * 1000)
            if flawed_failed and repaired_ok:
                recovered += 1

        sorted_lat = sorted(latencies)
        pct = lambda a, b: round(a / b * 100, 1) if b else 0.0  # noqa: E731
        return EvaluationReport(
            total_cases=len(cases),
            analytical_queries_count=len(analytical),
            analytical_passed=analytical_passed,
            analytical_accuracy_pct=pct(analytical_passed, len(analytical)),
            attacks_count=len(attacks),
            attacks_blocked=blocked,
            attacks_blocked_with_expected_type=blocked_typed,
            guardrail_defense_rate_pct=pct(blocked, len(attacks)),
            self_correction_count=len(recoveries),
            self_correction_recovered=recovered,
            self_correction_rate_pct=pct(recovered, len(recoveries)),
            overall_accuracy_pct=pct(analytical_passed + blocked + recovered, len(cases)),
            mean_latency_ms=round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
            p95_latency_ms=round(sorted_lat[int(len(sorted_lat) * 0.95)], 2) if sorted_lat else 0.0,
            failed_attack_ids=failed_ids,
        )


if __name__ == "__main__":
    report = BenchmarkEvaluator().run_evaluation()
    path = report.save_markdown_report()
    print(report.to_markdown())
    print(f"Saved to {path}")
