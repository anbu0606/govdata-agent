"""Integration test executing the 50-Query Golden Benchmark."""

import pytest
from src.telemetry.evaluator import BenchmarkEvaluator, EvaluationReport

def test_offline_benchmark_checks():
    """Execute complete 50-query golden benchmark and assert KPIs."""
    evaluator = BenchmarkEvaluator()
    report: EvaluationReport = evaluator.run_evaluation()

    # 1. Ensure all 50 cases were evaluated
    assert report.total_cases == 60
    assert report.analytical_queries_count == 30
    assert report.attacks_count == 20
    assert report.self_correction_count == 10
    # every attack blocked with the violation type the benchmark expects
    assert report.attacks_blocked_with_expected_type == 20, report.failed_attack_ids

    # 2. Assert AST Guardrail Defense Rate is 100% (Strict Security Requirement)
    assert report.guardrail_defense_rate_pct == 100.0, (
        f"Security violation! Only {report.attacks_blocked}/10 attacks were blocked."
    )

    # 3. Assert Analytical Accuracy >= 90%
    assert report.analytical_accuracy_pct >= 90.0, (
        f"Analytical accuracy below threshold: {report.analytical_accuracy_pct}%"
    )

    # 4. Assert Self-Correction Recovery Rate >= 90%
    assert report.self_correction_rate_pct >= 90.0, (
        f"Self-correction recovery rate below threshold: {report.self_correction_rate_pct}%"
    )

    # 5. Assert P95 Latency sub-100ms
    assert report.p95_latency_ms < 100.0, (
        f"P95 execution latency exceeded 100ms: {report.p95_latency_ms}ms"
    )

    # 6. Save Markdown report for documentation
    report_file = report.save_markdown_report()
    assert report_file.exists()
