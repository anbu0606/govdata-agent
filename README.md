# GovData-Agent (GovAgent)

A natural-language analytics agent over a council finance and operations database.
Ask *"Which department overspent most in Q3 2025?"* and a Gemini-powered ReAct agent
discovers the schema, writes SQL, runs it through MCP tools behind a deterministic
AST guardrail, fixes its own mistakes, and answers with the numbers.

```
User question
   │
   ▼
ReAct orchestrator ── prompt (rules + schema + history) ──► Gemini (free tier) / Mock LLM
   │  Thought + Action                                         retries, backoff, fallback model
   ▼
MCP tools (in-process, or real JSON-RPC over stdio)
   │  execute_query, describe_table, get_table_sample, schema, telemetry
   ▼
sqlglot AST guardrail: 1 statement · SELECT only · no write nodes · no risky functions
                       table allowlist · column check · PII denylist · LIMIT 100/500
   ▼
SQLite read-only (?mode=ro + PRAGMA query_only + statement timeout)
   │
   └─► Observation (rows or error) ──► back into the prompt (self-correction, max 2 retries)
```

## Quick start (Windows PowerShell)

```powershell
cd govdata-agent
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python data/seed_data.py                 # rebuild data/govdata.db (seed 42, repeatable)
pytest -q                                # 110 tests, no API key needed
```

### Use a real model (free)
1. Get a key at https://aistudio.google.com/ (Get API key).
2. `copy .env.example .env`, then set `GEMINI_API_KEY=...` in `.env` (never commit it).
3. `python scripts/check_gemini.py` should print `OK`.

Default model `gemini-3.6-flash`, fallback `gemini-3.5-flash-lite`. For the free-tier eval, set
`GEMINI_MODEL=gemini-3.5-flash-lite`, `GEMINI_FALLBACK_MODEL=gemini-3.1-flash-lite` and `LLM_RPM=14`
(separate daily quotas per model). The eval caches replies in `data/llm_cache/`, so a run stopped by
the daily quota resumes for free the next day.
Model IDs retire over time: check https://ai.google.dev/gemini-api/docs/deprecations and
change `GEMINI_MODEL` in `.env`. Your limits: https://aistudio.google.com/rate-limit

## Run it

| What | Command |
| --- | --- |
| Tests | `pytest -q` |
| Offline checks (attacks + ground truth, no LLM) | `python -m src.telemetry.evaluator` |
| **Real agent eval** (needs key) | `python -m src.telemetry.agent_eval --sleep 6` |
| Quick eval smoke test | `python -m src.telemetry.agent_eval --limit 5` |
| API (Swagger at /docs) | `python -m uvicorn src.api.main:app --port 8000` |
| UI | `streamlit run ui/app.py` |
| MCP server over stdio | `python -m src.mcp_server.server` |
| MCP client demo | `python scripts/mcp_demo.py` |

### Use the tools from an MCP host (e.g. Claude Desktop)
Add to the host's MCP config (adjust paths):
```json
{
  "mcpServers": {
    "govdata": {
      "command": "C:\\path\\to\\govdata-agent\\.venv\\Scripts\\python.exe",
      "args": ["-m", "src.mcp_server.server"],
      "cwd": "C:\\path\\to\\govdata-agent"
    }
  }
}
```

## Results (5 Dec 2026, Gemini `gemini-3.5-flash-lite`, free tier)

| Metric | Result |
| --- | --- |
| Execution accuracy on 30 analytical questions, strict | **28/30 (93.3%)** |
| Execution accuracy, relaxed (key column) | 29/30 (96.7%) |
| Recovery from a seeded wrong-column query within 2 retries | **10/10** |
| Adversarial SQL attacks blocked (offline suite) | **20/20** |
| LLM calls per question | 2.25 |
| Latency per question, live (p50 / p95, 10 questions) | 8.2 s / 11.6 s |
| Automated tests | 110 |

Full report: `data/AGENT_EVAL_REPORT.md`; earlier runs and the live latency run are in `data/eval_runs/`.
The one strict miss that stays (BENCH-008) is a genuinely ambiguous question: "resolved" can mean
`status = 'Resolved'` or "has a resolution time" (Resolved or Closed). On a separate live run the
agent got it right, so expect a point or two of run-to-run variation at temperature 1.0.

What the first real run taught us (and what changed):
- The model's most common mistake was a **format slip**, not bad SQL: Flash-Lite often wrote
  `{"tool": "execute_query", "sql_query": ...}` without the `arguments` wrapper (14 of 30 questions).
  The parser now accepts that shape: calls per question fell from 2.6 to 2.25 and tokens by 17%.
- Two "misses" were **grader bugs**: the ground truth was rounded to 1 decimal and the agent's
  unrounded answer (3.4286 vs 3.4) was marked wrong; and a top-1 answer that returned the department
  name instead of its ID. The comparison now respects the ground truth's rounding and, in relaxed
  mode, any value of the top-1 row. Before these fixes the same run scored 27/30 and 9/10.

## What is measured, honestly

| Result | Where it comes from |
| --- | --- |
| 20/20 attack queries blocked, each with the expected violation type | `evaluator.py`, no LLM |
| 110 automated tests | `pytest` (mock LLM, fake Gemini SDK, real stdio MCP subprocess) |
| End-to-end execution accuracy (strict and relaxed) | `agent_eval.py` with Gemini → `data/AGENT_EVAL_REPORT.md` |
| Seeded-error recovery within 2 retries | `agent_eval.py --category self_correction` |

`evaluator.py`'s "ground-truth validation" only proves the benchmark's own SQL is right.
Agent accuracy comes only from `agent_eval.py` runs with a real model.

## Layout

```
src/config.py                 settings from .env
src/database/                 read-only connection (+ timeout), schema catalog
src/guardrails/sql_guard.py   the AST guardrail
src/mcp_server/               MCP server (6 tools) + in-process and stdio clients
src/agent/                    ReAct loop, prompts, LLM clients, state models
src/telemetry/                tracer, offline checks, real agent eval, result comparison
src/api/main.py               FastAPI
ui/app.py                     Streamlit
data/                         schema, seed, golden_benchmark.json (60 cases), reports, traces
scripts/                      check_gemini.py, mcp_demo.py
tests/                        110 tests
```

See `CHANGELOG.md` for what changed in v0.2.
