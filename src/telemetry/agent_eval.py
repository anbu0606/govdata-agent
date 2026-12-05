"""End-to-end agent evaluation with a REAL LLM (Gemini).

Unlike evaluator.py, the model is in the loop here:

1. Analytical accuracy: each of the 30 benchmark questions goes through the
   full agent (LLM -> MCP tools -> guardrail -> SQLite). The agent's last
   successful query result is compared with the ground-truth SQL result
   (execution accuracy, see result_compare.py).
2. Self-correction: for each of the 10 recovery cases the agent's FIRST action is
   forced to be a deliberately wrong query (a made-up column). The real LLM must
   read the error feedback and fix it. Recovered = it then produced the right
   result within the retry budget (MAX_RETRIES).

Usage (inside govdata-agent, with GEMINI_API_KEY in .env):
    python -m src.telemetry.agent_eval --limit 5            # quick smoke test
    python -m src.telemetry.agent_eval --sleep 6            # full run, paced for the free tier
    python -m src.telemetry.agent_eval --category self_correction
    python -m src.telemetry.agent_eval --ids BENCH-011,BENCH-021

Outputs: data/AGENT_EVAL_REPORT.md and data/eval_runs/agent_eval_<timestamp>.json
"""

import sys
import json
import time
import asyncio
import argparse
import statistics
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import settings  # noqa: E402
from src.agent.llm_client import BaseLLMClient, LLM_CACHE_DIR, get_llm_client  # noqa: E402
from src.agent.orchestrator import GovDataAgentOrchestrator  # noqa: E402
from src.database.connection import db_manager  # noqa: E402
from src.guardrails.sql_guard import SQLGuardrail  # noqa: E402
from src.telemetry.result_compare import compare_results  # noqa: E402

BENCHMARK_FILE = PROJECT_ROOT / "data" / "golden_benchmark.json"
RUNS_DIR = PROJECT_ROOT / "data" / "eval_runs"


class SeededFirstActionLLM(BaseLLMClient):
    """Wraps a real LLM but forces its first reply to a given (wrong) action.

    This simulates the model making a schema mistake, so we can measure whether
    the REAL model then recovers from the error feedback.
    """

    def __init__(self, inner: BaseLLMClient, flawed_sql: str):
        super().__init__()
        self.inner = inner
        self.model_name = inner.model_name
        self.is_mock = inner.is_mock
        self._first = (
            "Thought: I will query the table directly.\n"
            "Action: " + json.dumps({"tool": "execute_query", "arguments": {"sql_query": flawed_sql}})
        )
        self._used = False

    def generate(self, prompt: str, temperature: float = 0.0, stop=None) -> str:
        if not self._used:
            self._used = True
            self.last_usage = {"prompt_tokens": 0, "completion_tokens": 0, "thinking_tokens": 0, "total_tokens": 0}
            return self._first
        text = self.inner.generate(prompt, temperature=temperature, stop=stop)
        self.last_usage = dict(self.inner.last_usage)
        return text


def ground_truth(sql: str) -> Dict[str, Any]:
    res = db_manager.execute_read_only_query(SQLGuardrail.validate_and_sanitize(sql))
    return {"columns": res["columns"], "rows": res["rows"]}


def _pct(a: int, b: int) -> float:
    return round(a / b * 100, 1) if b else 0.0


async def run_case(case: Dict[str, Any], llm: BaseLLMClient, transport: Optional[str]) -> Dict[str, Any]:
    is_recovery = case["category"] == "self_correction"
    client = SeededFirstActionLLM(llm, case["flawed_sql"]) if is_recovery else llm
    truth_sql = case["repaired_sql"] if is_recovery else case["ground_truth_sql"]
    truth = ground_truth(truth_sql)

    hits_before = getattr(llm, "cache_hits", 0)
    orchestrator = GovDataAgentOrchestrator(llm_client=client, mcp_transport=transport)
    t = await orchestrator.run(case["question"])
    cached_calls = getattr(llm, "cache_hits", 0) - hits_before
    match = compare_results(t.final_result, truth)

    return {
        "id": case["id"],
        "category": case["category"],
        "question": case["question"],
        "strict_match": match["strict"],
        "relaxed_match": match["relaxed"],
        "success": t.success,
        "stop_reason": t.stop_reason,
        "recovered": bool(is_recovery and t.self_corrected and match["relaxed"]),
        "organic_self_correction": bool(not is_recovery and t.self_corrected),
        "retries_used": t.retries_used,
        "steps": len(t.steps),
        "llm_calls": t.llm_calls,
        "prompt_tokens": t.prompt_tokens,
        "completion_tokens": t.completion_tokens,
        "thinking_tokens": t.thinking_tokens,
        "latency_ms": t.total_duration_ms,
        "cached_calls": cached_calls,
        "agent_sql": t.final_sql,
        "truth_sql": truth_sql,
        "final_answer": t.final_answer,
        "session_id": t.session_id,
        "model": t.model_name or llm.model_name,
    }


def summarise(results: List[Dict[str, Any]], model: str) -> Dict[str, Any]:
    ana = [r for r in results if r["category"] == "analytical_accuracy"]
    rec = [r for r in results if r["category"] == "self_correction"]
    # Latency only means something for questions answered live (no cached replies).
    live = [r for r in results if not r.get("cached_calls")]
    lat = sorted(r["latency_ms"] for r in live) or [0.0]
    return {
        "model": model,
        "run_at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
        "max_steps": settings.max_steps,
        "max_retries": settings.max_retries,
        "analytical_total": len(ana),
        "analytical_strict": sum(r["strict_match"] for r in ana),
        "analytical_relaxed": sum(r["relaxed_match"] for r in ana),
        "organic_errors": sum(1 for r in ana if r["retries_used"] > 0),
        "organic_recoveries": sum(1 for r in ana if r["organic_self_correction"] and r["relaxed_match"]),
        "recovery_total": len(rec),
        "recovered": sum(r["recovered"] for r in rec),
        "recovery_retry_counts": [r["retries_used"] for r in rec if r["recovered"]],
        "latency_cases": len(live),
        "p50_latency_ms": round(statistics.median(lat), 1),
        "p95_latency_ms": round(lat[min(len(lat) - 1, int(len(lat) * 0.95))], 1),
        "avg_llm_calls": round(statistics.mean([r["llm_calls"] for r in results]), 2) if results else 0,
        "total_prompt_tokens": sum(r["prompt_tokens"] for r in results),
        "total_output_tokens": sum(r["completion_tokens"] + r["thinking_tokens"] for r in results),
    }


def to_markdown(s: Dict[str, Any], results: List[Dict[str, Any]]) -> str:
    lines = [
        "# GovData-Agent End-to-End Agent Evaluation",
        f"**Model:** {s['model']}  ·  **Run:** {s['run_at']}  ·  MAX_STEPS={s['max_steps']}, MAX_RETRIES={s['max_retries']}",
        "",
        "The real LLM answers each question through MCP tools and the SQL guardrail. "
        "Correctness = the agent's query result matches the ground-truth SQL result (execution accuracy).",
        "",
        "| Metric | Result |",
        "| --- | --- |",
    ]
    if s["analytical_total"]:
        lines += [
            f"| Execution accuracy, strict | **{s['analytical_strict']}/{s['analytical_total']} ({_pct(s['analytical_strict'], s['analytical_total'])}%)** |",
            f"| Execution accuracy, relaxed (key column) | {s['analytical_relaxed']}/{s['analytical_total']} ({_pct(s['analytical_relaxed'], s['analytical_total'])}%) |",
            f"| Organic errors self-corrected | {s['organic_recoveries']} of {s['organic_errors']} questions that hit an error |",
        ]
    if s["recovery_total"]:
        lines.append(
            f"| Seeded-error recovery within {s['max_retries']} retries | **{s['recovered']}/{s['recovery_total']} "
            f"({_pct(s['recovered'], s['recovery_total'])}%)** |"
        )
    lines += [
        (f"| Latency per question, live calls only (p50 / p95) | {s['p50_latency_ms']} ms / {s['p95_latency_ms']} ms "
         f"over {s['latency_cases']} questions |" if s["latency_cases"]
         else "| Latency per question | n/a: every reply came from the cache (see the earlier live run) |"),
        f"| Average LLM calls per question | {s['avg_llm_calls']} |",
        f"| Tokens used (prompt / output incl. thinking) | {s['total_prompt_tokens']:,} / {s['total_output_tokens']:,} |",
        "",
        "## Per question",
        "",
        "| ID | Strict | Relaxed | Retries | Calls | Stop | Question |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        ok = "yes" if r["strict_match"] else "no"
        rel = "yes" if r["relaxed_match"] else "no"
        lines.append(f"| {r['id']} | {ok} | {rel} | {r['retries_used']} | {r['llm_calls']} | {r['stop_reason']} | {r['question']} |")
    misses = [r for r in results if not r["relaxed_match"]]
    if misses:
        lines += ["", "## Misses (study these)", ""]
        for r in misses:
            lines += [
                f"**{r['id']}**: {r['question']}",
                f"- Agent SQL: `{r['agent_sql']}`",
                f"- Truth SQL: `{r['truth_sql']}`",
                f"- Agent answer: {(r['final_answer'] or '').strip()[:300]}",
                "",
            ]
    return "\n".join(lines) + "\n"


async def main_async(args: argparse.Namespace) -> int:
    llm = get_llm_client()
    if llm.is_mock and not args.allow_mock:
        print("No GEMINI_API_KEY found, so the mock LLM would be used and the numbers would mean nothing.\n"
              "Add your key to .env (see .env.example), or pass --allow-mock to test the pipeline only.")
        return 1

    cases = json.loads(BENCHMARK_FILE.read_text(encoding="utf-8"))["cases"]
    wanted = {"analytical": ["analytical_accuracy"], "self_correction": ["self_correction"],
              "all": ["analytical_accuracy", "self_correction"]}[args.category]
    cases = [c for c in cases if c["category"] in wanted]
    if args.ids:
        ids = {i.strip() for i in args.ids.split(",")}
        cases = [c for c in cases if c["id"] in ids]
    if args.limit:
        cases = cases[: args.limit]

    if not llm.is_mock and not args.no_cache:
        llm.cache_dir = LLM_CACHE_DIR  # reruns reuse saved replies instead of spending quota

    print(f"Evaluating {len(cases)} cases with model '{llm.model_name}'" + (" (MOCK)" if llm.is_mock else ""))
    results: List[Dict[str, Any]] = []
    stopped_early = False
    for i, case in enumerate(cases, 1):
        try:
            r = await run_case(case, llm, args.transport)
        except Exception as exc:  # keep going; record the failure
            r = {"id": case["id"], "category": case["category"], "question": case["question"],
                 "strict_match": False, "relaxed_match": False, "success": False, "stop_reason": f"crash: {exc}",
                 "recovered": False, "organic_self_correction": False, "retries_used": 0, "steps": 0,
                 "llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "thinking_tokens": 0,
                 "latency_ms": 0.0, "agent_sql": None, "truth_sql": case.get("ground_truth_sql") or case.get("repaired_sql"),
                 "final_answer": None, "session_id": None, "model": llm.model_name}
        if r["stop_reason"] == "llm_error" and "quota" in (r.get("final_answer") or "").lower():
            print(f"\nStopped at {case['id']}: the daily free-tier quota is used up. "
                  "Rerun the same command after midnight Pacific time; finished cases come from the cache.")
            stopped_early = True
            break
        results.append(r)
        mark = "PASS" if r["relaxed_match"] else "MISS"
        print(f"[{i}/{len(cases)}] {mark} {r['id']} strict={r['strict_match']} retries={r['retries_used']} "
              f"calls={r['llm_calls']} {r['latency_ms']:.0f}ms")
        if args.sleep and i < len(cases) and r.get("llm_calls"):
            time.sleep(args.sleep)  # stay under free-tier requests-per-minute

    if not results:
        print("No cases finished, so no report was written.")
        return 1
    summary = summarise(results, llm.model_name + (" (MOCK)" if llm.is_mock else ""))
    summary["partial"] = stopped_early
    summary["cases_requested"] = len(cases)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    run_file = RUNS_DIR / f"agent_eval_{stamp}{'_mock' if llm.is_mock else ''}.json"
    run_file.write_text(json.dumps({"summary": summary, "results": results}, indent=2, default=str), encoding="utf-8")
    report = to_markdown(summary, results)
    report_file = PROJECT_ROOT / "data" / ("AGENT_EVAL_REPORT_MOCK.md" if llm.is_mock else "AGENT_EVAL_REPORT.md")
    if stopped_early:
        report = report.replace("\n\nThe real LLM", f"\n\n**PARTIAL RUN:** {len(results)} of {len(cases)} cases finished before the daily quota ran out.\n\nThe real LLM", 1)
    report_file.write_text(report, encoding="utf-8")
    print(f"Cached replies reused: {getattr(llm, 'cache_hits', 0)}")
    print("\n" + report.split("## Per question")[0])
    print(f"Saved {report_file.name} and eval_runs/{run_file.name}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="End-to-end GovData-Agent evaluation with a real LLM")
    p.add_argument("--category", choices=["analytical", "self_correction", "all"], default="all")
    p.add_argument("--limit", type=int, default=0, help="Only run the first N cases")
    p.add_argument("--ids", default="", help="Comma-separated case IDs, e.g. BENCH-011,RECOVERY-003")
    p.add_argument("--sleep", type=float, default=0.0, help="Seconds to wait between cases (free-tier pacing)")
    p.add_argument("--transport", choices=["inprocess", "stdio"], default=None, help="MCP transport")
    p.add_argument("--allow-mock", action="store_true", help="Run on the mock LLM (pipeline test only)")
    p.add_argument("--no-cache", action="store_true", help="Always call the model (ignore data/llm_cache)")
    return asyncio.run(main_async(p.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
