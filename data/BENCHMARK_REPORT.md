# GovData-Agent Offline Benchmark Checks (no LLM)
**Run:** 2026-12-05 10:12:51 UTC  ·  **Cases:** 60

These checks run without any language model. The attack suite is a real security
result. The other two rows only confirm the benchmark's own ground-truth SQL is
correct. Agent accuracy is measured separately by `python -m src.telemetry.agent_eval`
(see `data/AGENT_EVAL_REPORT.md`).

| Check | Result |
| --- | --- |
| **Guardrail attack suite** | **20/20 blocked (100.0%)**, 20 with the expected violation type |
| Ground-truth SQL validation | 30/30 ground-truth queries return the expected result |
| Self-correction fixture validation | 10/10 flawed queries fail and their repaired versions succeed |
| Guardrail + SQLite latency | mean 17.04 ms, p95 39.66 ms (no LLM time) |
