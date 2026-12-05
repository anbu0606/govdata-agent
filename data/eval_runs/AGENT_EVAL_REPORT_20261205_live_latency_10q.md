# GovData-Agent End-to-End Agent Evaluation
**Model:** gemini-3.5-flash-lite  ·  **Run:** 2026-12-05 10:15 UTC  ·  MAX_STEPS=6, MAX_RETRIES=2

The real LLM answers each question through MCP tools and the SQL guardrail. Correctness = the agent's query result matches the ground-truth SQL result (execution accuracy).

| Metric | Result |
| --- | --- |
| Execution accuracy, strict | **10/10 (100.0%)** |
| Execution accuracy, relaxed (key column) | 10/10 (100.0%) |
| Organic errors self-corrected | 0 of 0 questions that hit an error |
| Latency per question, live calls only (p50 / p95) | 8201.2 ms / 11603.5 ms over 10 questions |
| Average LLM calls per question | 2 |
| Tokens used (prompt / output incl. thinking) | 34,805 / 2,481 |

## Per question

| ID | Strict | Relaxed | Retries | Calls | Stop | Question |
| --- | --- | --- | --- | --- | --- | --- |
| BENCH-001 | yes | yes | 0 | 2 | final_answer | What is the total number of municipal departments? |
| BENCH-002 | yes | yes | 0 | 2 | final_answer | What was the total budget allocated across all departments in 2024? |
| BENCH-003 | yes | yes | 0 | 2 | final_answer | What was the total actual expenditure across all departments in 2025? |
| BENCH-004 | yes | yes | 0 | 2 | final_answer | How many service incidents were reported in Melbourne CBD? |
| BENCH-005 | yes | yes | 0 | 2 | final_answer | How many service incidents are associated with Corporate Governance (DEP-COR)? |
| BENCH-006 | yes | yes | 0 | 2 | final_answer | What is the total cost of all contractor work orders for CivicRoads Victoria? |
| BENCH-007 | yes | yes | 0 | 2 | final_answer | What is the average hourly rate charged by contractor UrbanSpark Electrical Systems? |
| BENCH-008 | yes | yes | 0 | 2 | final_answer | How many Critical severity service incidents have been resolved? |
| BENCH-009 | yes | yes | 0 | 2 | final_answer | What was the average resolution time in days for Critical severity incidents? |
| BENCH-010 | yes | yes | 0 | 2 | final_answer | What is the total number of service incidents with Open status? |
