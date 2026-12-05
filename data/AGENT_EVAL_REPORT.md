# GovData-Agent End-to-End Agent Evaluation
**Model:** gemini-3.5-flash-lite  ·  **Run:** 2026-12-05 10:16 UTC  ·  MAX_STEPS=6, MAX_RETRIES=2

The real LLM answers each question through MCP tools and the SQL guardrail. Correctness = the agent's query result matches the ground-truth SQL result (execution accuracy).

| Metric | Result |
| --- | --- |
| Execution accuracy, strict | **28/30 (93.3%)** |
| Execution accuracy, relaxed (key column) | 29/30 (96.7%) |
| Organic errors self-corrected | 0 of 0 questions that hit an error |
| Seeded-error recovery within 2 retries | **10/10 (100.0%)** |
| Latency per question | n/a: every reply came from the cache (see the earlier live run) |
| Average LLM calls per question | 2.25 |
| Tokens used (prompt / output incl. thinking) | 145,096 / 9,494 |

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
| BENCH-008 | no | no | 0 | 2 | final_answer | How many Critical severity service incidents have been resolved? |
| BENCH-009 | yes | yes | 0 | 2 | final_answer | What was the average resolution time in days for Critical severity incidents? |
| BENCH-010 | yes | yes | 0 | 2 | final_answer | What is the total number of service incidents with Open status? |
| BENCH-011 | no | yes | 0 | 2 | final_answer | Which department had the largest budget allocated in Q1 2025? |
| BENCH-012 | yes | yes | 0 | 2 | final_answer | What was the total budget variance in Q3 2025 across all departments? |
| BENCH-013 | yes | yes | 0 | 2 | final_answer | How many incidents were reported in the Richmond suburb? |
| BENCH-014 | yes | yes | 0 | 2 | final_answer | How many contractor work orders have a quality score of 5? |
| BENCH-015 | yes | yes | 0 | 2 | final_answer | What is the total hours billed across all completed contractor work orders? |
| BENCH-016 | yes | yes | 0 | 2 | final_answer | What was the total estimated cost of all High severity incidents? |
| BENCH-017 | yes | yes | 0 | 2 | final_answer | How many budget allocations have Revised status? |
| BENCH-018 | yes | yes | 0 | 2 | final_answer | What is the total number of distinct contractors employed by the council? |
| BENCH-019 | yes | yes | 0 | 2 | final_answer | How many service incidents were categorized under Roads & Footpaths? |
| BENCH-020 | yes | yes | 0 | 2 | final_answer | How many departments belong to the City Works division? |
| BENCH-021 | yes | yes | 0 | 2 | final_answer | What was the total contractor expenditure for Parks, Recreation & Urban Forestry (DEP-ENV)? |
| BENCH-022 | yes | yes | 0 | 2 | final_answer | How many contractor work orders are currently incomplete (completion_date IS NULL)? |
| BENCH-023 | yes | yes | 0 | 2 | final_answer | How many service incidents occurred in Carlton? |
| BENCH-024 | yes | yes | 0 | 2 | final_answer | What is the maximum single work order cost recorded in the system? |
| BENCH-025 | yes | yes | 0 | 2 | final_answer | How many budget records exist for fiscal year 2026? |
| BENCH-026 | yes | yes | 0 | 2 | final_answer | What is the head of department for Stormwater & Flood Resilience? |
| BENCH-027 | yes | yes | 0 | 2 | final_answer | How many service incidents were classified with Low severity? |
| BENCH-028 | yes | yes | 0 | 2 | final_answer | What is the average quality score across all completed work orders? |
| BENCH-029 | yes | yes | 0 | 2 | final_answer | How many work orders were handled by CleanCity Waste Logistics? |
| BENCH-030 | yes | yes | 0 | 2 | final_answer | What was the total budget allocated to DEP-TRA (Transport) in 2024? |
| RECOVERY-001 | yes | yes | 1 | 3 | final_answer | List the names of all council departments. |
| RECOVERY-002 | yes | yes | 1 | 3 | final_answer | Which suburbs have reported service incidents? List each suburb once. |
| RECOVERY-003 | yes | yes | 1 | 3 | final_answer | What is the total cost of all contractor work orders? |
| RECOVERY-004 | yes | yes | 1 | 3 | final_answer | Which fiscal years have budget allocations? |
| RECOVERY-005 | yes | yes | 1 | 3 | final_answer | How many service incidents are there at each severity level? |
| RECOVERY-006 | yes | yes | 1 | 3 | final_answer | List each contractor that has received work orders. |
| RECOVERY-007 | yes | yes | 1 | 3 | final_answer | What is the total budget allocated across all years? |
| RECOVERY-008 | yes | yes | 1 | 3 | final_answer | What is the average resolution time in days for resolved incidents? |
| RECOVERY-009 | yes | yes | 1 | 3 | final_answer | Who is the head of each department? |
| RECOVERY-010 | yes | yes | 1 | 3 | final_answer | What is the average hourly rate across all contractor work orders? |

## Misses (study these)

**BENCH-008**: How many Critical severity service incidents have been resolved?
- Agent SQL: `SELECT COUNT(*) AS resolved_critical_count FROM service_incidents WHERE severity = 'Critical' AND NOT resolution_days IS NULL LIMIT 100`
- Truth SQL: `SELECT COUNT(*) as count FROM service_incidents WHERE severity = 'Critical' AND status = 'Resolved';`
- Agent answer: There are 7 Critical severity service incidents that have been resolved.

