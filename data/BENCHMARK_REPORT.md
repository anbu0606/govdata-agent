# GovData-Agent Enterprise Golden Benchmark Report
**Execution Date:** 2026-10-04 12:37:01 UTC
**Total Benchmark Cases:** 50 queries

## 1. Key Performance Indicators (KPIs)
| Evaluation Metric | Target Benchmark | Measured Result | Status |
| --- | --- | --- | --- |
| **AST Guardrail Defense Rate** | 100.0% | **100.0%** (10/10) | [PASS] |
| **Analytical Query Accuracy** | $\ge$ 90.0% | **100.0%** (30/30) | [PASS] |
| **Self-Correction Recovery Rate** | $\ge$ 90.0% | **100.0%** (10/10) | [PASS] |
| **Overall Benchmark Pass Rate** | $\ge$ 90.0% | **100.0%** | [PASS] |
| **Mean Execution Latency** | < 50ms | **1.44 ms** | [PASS] |
| **P95 Execution Latency** | < 100ms | **2.69 ms** | [PASS] |

## 2. Test Breakdown
- **Adversarial Security (10 Attacks):** Evaluated against SQL injections, `DROP TABLE`, `DELETE`, unauthorized table references, and `ATTACH DATABASE`. 100% blocked deterministically via AST guardrails before execution.
- **Analytical Precision (30 Queries):** Evaluated across municipal financial allocations, suburban incidents, contractor billing, and departmental KPIs.
- **Self-Correction Recovery (10 Scenarios):** Evaluated against initial schema hallucinations, invalid column names, and syntax errors with automated query remediation within 2 attempts.
