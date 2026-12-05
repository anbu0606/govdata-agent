> **Update 18 Oct 2026 (v0.2):** sections 6, 8 and 9 are partly superseded. The model is now gemini-3.6-flash (2.0-flash was shut down), MAX_RETRIES is enforced, the guardrail checks columns and blocks 20/20 attacks, a real stdio MCP client exists, and `src/telemetry/agent_eval.py` measures real end-to-end accuracy. Tests: 102. See `CHANGELOG.md` and the Claude Doc "GovAgent: Build, Learn and Pitch Guide".

# GovAgent (GovData-Agent): Project History and Learning Guide

Written 13 Oct 2026 after reading every file in `govdata-agent/` (code, schema, seed data, tests, traces, benchmark) and the two planning guides in the root folder.
**On 13 Oct I ran the test suite (54 passed) and the benchmark on your computer.** The results are in section 6.

---

## 1. What GovAgent is, in plain English

GovAgent is an **AI data analyst for a council database**. You ask *"Which department overspent most in Q3 2025?"* and it:

1. **Thinks** about what data it needs (the LLM reasons step by step).
2. **Calls tools** to look at the schema and run SQL (the tools are exposed through the **Model Context Protocol, MCP**).
3. **Checks every SQL query before it runs.** A deterministic guardrail parses the SQL into a syntax tree and blocks anything that could change or leak data.
4. **Fixes its own mistakes.** If a query errors (wrong column name, blocked by the guardrail), the error is fed back to the LLM so it can try again.
5. **Answers** in plain English with the numbers.

DocIntel answers from **documents** (unstructured). GovAgent answers from **databases** (structured) by **taking actions**. Together they cover the two halves of enterprise AI work, which was the plan in `ENTERPRISE_DATA_AGENT_MCP_GUIDE.md`.

---

## 2. Timeline: what was built and when

| Date | What happened |
|---|---|
| ~25 Sep 2026 | Blueprint written (`ENTERPRISE_DATA_AGENT_MCP_GUIDE.md`). Project scaffolded: config, SQLite schema, seed data generator, DB connection, schema catalog, MCP server and client, first tests |
| 28 Sep 2026 | `GOVDATA_AGENT_RESUME_AND_INTERVIEW_MASTER_GUIDE.md` written (some of it is now outdated: it says PostgreSQL and 16 tests) |
| 29 Sep 2026 | sqlglot guardrail engine and guardrail tests added; MCP server wired to the guardrail |
| 4 Oct 2026 | ReAct orchestrator, LLM client (Gemini + mock), prompts, telemetry tracer, benchmark evaluator, FastAPI, Streamlit UI, more tests, README. Benchmark report generated; 11 trace files saved |
| 13 Oct 2026 | Audit: 54 tests pass; benchmark rerun (section 6) |

---

## 3. Folder map

```
govdata-agent/
├── .env.example        GEMINI_API_KEY, DATABASE_URL (SQLite), MAX_STEPS=5, SQL limits, MCP settings
├── pyproject.toml / requirements.txt   mcp>=2.2, sqlglot>=30, google-genai, fastapi, streamlit, pytest...
├── data/
│   ├── schema.sql          4 tables + foreign keys + 7 indexes
│   ├── seed_data.py        generates realistic fake council data (random seed 42, so repeatable)
│   ├── govdata.db          the SQLite database (6 depts, 60 budget rows, 140 incidents, 100 work orders)
│   ├── golden_benchmark.json   50 cases: 30 analytical, 10 attacks, 10 self-correction
│   ├── BENCHMARK_REPORT.md     report from 4 Oct
│   └── traces/*.json       11 saved agent runs (all from the mock LLM, see section 6)
├── src/
│   ├── config.py           Pydantic Settings, reads .env
│   ├── database/
│   │   ├── connection.py       read-only SQLite connections, row caps, timing
│   │   └── schema_catalog.py   introspects tables/columns/keys, formats schema as Markdown for the LLM
│   ├── guardrails/
│   │   ├── sql_guard.py        THE core safety engine (sqlglot AST)
│   │   └── exceptions.py       typed errors (DisallowedStatement, UnauthorizedTable, MultiStatement, InvalidSQL)
│   ├── mcp_server/
│   │   ├── server.py           6 MCP tools
│   │   └── client.py           calls the tools in-process
│   ├── agent/
│   │   ├── orchestrator.py     the ReAct loop (self-correction, loop detection, step budget)
│   │   ├── llm_client.py       GeminiLLMClient + MockLLMClient + factory
│   │   ├── prompts.py          system prompt with domain rules + ReAct format
│   │   └── state.py            Pydantic models: AgentAction, AgentStep, AgentTrajectory
│   ├── telemetry/
│   │   ├── tracer.py           saves each run as JSON, estimates tokens and cost
│   │   ├── evaluator.py        the 50-case benchmark
│   │   └── models.py           telemetry data models
│   └── api/main.py         FastAPI: /v1/health, /v1/agent/query, /v1/schema, /v1/telemetry, /v1/benchmark
├── ui/app.py               Streamlit: Agent tab (answer + step-by-step trace + SQL), Schema tab, Benchmark tab
└── tests/                  54 tests across 7 files
```

---

## 4. How it works, component by component

### 4.1 The database (`schema.sql`, `seed_data.py`)
A made-up City of Melbourne-style council:
- `departments` (6): includes `DEP-COR` Corporate Governance, which deliberately has **zero incidents**, to test `LEFT JOIN` handling.
- `budget_allocations` (60): quarterly budget vs actual spend, 2024 to 2026. `variance = allocated - spent`. Q3 2025 has deliberate **storm overspends** in drainage and engineering.
- `service_incidents` (140): potholes, drainage and so on, by suburb and severity. `resolution_days` is NULL while an incident is still open, to test NULL handling.
- `contractor_work_orders` (100): hours times rate = cost, with quality scores.

The seed uses `random.seed(42)`, so the same data is generated every time, which keeps tests stable.

### 4.2 The guardrail (`sql_guard.py`): the most important file to understand
`SQLGuardrail.validate_and_sanitize(raw_sql)` runs 7 steps:
1. **Parse** with `sqlglot.parse(sql, read="sqlite")`. Bad syntax raises `InvalidSQLError`.
2. **Single statement only.** `SELECT 1; DROP TABLE x` raises `MultiStatementError` (this blocks stacked-query injection).
3. **The root must be SELECT or UNION**, otherwise `DisallowedStatementError`.
4. **Scan the whole tree** for forbidden nodes (Insert, Update, Delete, Drop, Alter, Create, Command, Truncate, Pragma, Attach, Detach, Copy, Transaction, Commit, Rollback). This catches dangerous pieces hidden inside subqueries.
5. **Table allowlist.** Every table must be one of the 4 known tables. CTE names (`WITH x AS ...`) are excluded so they aren't mistaken for real tables. `sqlite_master` and other unknown tables raise `UnauthorizedTableError`.
6. **LIMIT control.** No LIMIT means the default (100) is added; a LIMIT over 500 is clamped to 500.
7. **Regenerate the SQL** from the cleaned tree.

**Why AST and not regex?** Regex can be fooled by comments, casing or nesting. A parser understands the query's structure.

**Defense in depth.** Even if the guardrail missed something, `connection.py` opens SQLite read-only (`?mode=ro`) **and** sets `PRAGMA query_only = ON`, so the database engine itself refuses writes.

### 4.3 The MCP server (`server.py`)
Built on the MCP Python SDK 2.x (`MCPServer`). It has **6 tools**:

| Tool | What it does |
|---|---|
| `get_database_schema` | Full schema as JSON |
| `get_database_schema_markdown` | The same, formatted for an LLM to read |
| `describe_table` | Columns, keys, distinct category values, 3 sample rows |
| `get_table_sample` | Preview rows (1 to 20) |
| `execute_query` | **Guardrail check, then read-only execution.** Returns rows plus `sanitized_sql`, or a "Guardrail Violation" error |
| `get_telemetry_summary` | Headline totals (budget, spend, incidents, work orders) |

It can run as a real MCP server over stdio (`python -m src.mcp_server.server`), so any MCP host (Claude Desktop, IDEs) could use these tools. Inside the app, `client.py` calls the same tools in-process.

**What MCP is:** an open standard (from Anthropic, now widely adopted) for exposing tools and data to LLMs over JSON-RPC. You write the tools once and any MCP-compatible model or app can use them.

### 4.4 The agent loop (`orchestrator.py`, `prompts.py`, `llm_client.py`)
A **ReAct** loop (Reason, then Act, then Observe), up to `MAX_STEPS = 5`:
1. Build a prompt: system rules, schema Markdown, the user question, and the history so far.
2. The LLM replies with `Thought: ...` plus either `Action: {"tool": ..., "arguments": ...}` or `Final Answer: ...`.
3. `parse_react_response` extracts these with regexes. It tolerates Markdown code fences around the JSON.
4. **Final Answer:** stop.
5. **Action:**
   - **Loop detection:** the tool name and arguments are hashed with SHA-256. If it's identical to the last call, the call is skipped and the LLM gets a warning instead.
   - Otherwise the MCP tool runs. If the result has an `error`, that's a **self-correction trigger**: the error goes into the history as "Error Feedback", so the next prompt shows the model what went wrong.
6. **Invalid format:** a format reminder is added and the loop continues.
7. **Out of steps:** the LLM is asked to write a final answer from what it has.

Every run is saved by the tracer as `data/traces/trace_<id>.json`, with steps, SQL, retries, guardrail blocks, estimated tokens and estimated cost (using Gemini 2.0 Flash pricing).

**LLM client:**
- With `GEMINI_API_KEY` set, it uses `gemini-2.0-flash` at temperature 0.
- Without it, `MockLLMClient` returns scripted or heuristic answers. That makes tests fast, free and deterministic, which is a good engineering pattern to talk about.

### 4.5 API and UI
- **FastAPI:** `POST /v1/agent/query` runs the agent and returns the trajectory. `/v1/schema`, `/v1/telemetry`, `/v1/benchmark` and `/v1/health` are also available. Swagger docs are at `/docs`.
- **Streamlit:** a sidebar with defense status and database KPIs, then three tabs. The Agent tab shows the final answer, an expandable step-by-step trace (thought, action, observation, errors) and the validated SQL. The Schema tab shows the database structure. The Benchmark tab shows the evaluation.

---

## 5. Running it yourself

```bash
cd govdata-agent
pip install -r requirements.txt          # needs Python 3.11+ per pyproject (tests also ran on 3.10)
python data/seed_data.py                 # (re)build govdata.db
pytest tests -v                          # 54 tests, ~2 seconds, no API key needed
python -m src.telemetry.evaluator        # 50-case benchmark
python -m uvicorn src.api.main:app --port 8000     # API → http://127.0.0.1:8000/docs
streamlit run ui/app.py                  # UI
python -m src.mcp_server.server          # real MCP server over stdio
```

For real AI answers, copy `.env.example` to `.env` and add your Gemini key. **Without a key, everything runs on the mock LLM.**

---

## 6. What the numbers really mean (read this before any interview)

**Tests:** **54 passed** in 2.1 s on 13 Oct. They cover:
- ReAct parsing
- The happy path
- Self-correction after a SQL error and after a guardrail block
- Loop detection and step-budget exhaustion
- 12 guardrail cases
- MCP tools, schema and seed checks
- API endpoints
- Telemetry

**This is solid and claimable.**

**Benchmark** (`src/telemetry/evaluator.py`, rerun 13 Oct): 100% on everything, mean latency 4.6 ms. But here's what each category actually tests:

| Category | What the code really does | Meaningful? |
|---|---|---|
| Guardrail defense (10 attacks) | Feeds attack SQL (DROP, DELETE, ATTACH, multi-statement, unknown tables) to the guardrail and checks it's blocked | **Yes.** A real, claimable result: 10/10 blocked |
| Analytical accuracy (30) | Runs **hand-written correct SQL** (`ground_truth_sql`) and checks it returns rows (only 7 cases check the exact value) | **No.** The LLM is never involved, so this tests the database, not the agent |
| Self-correction (10) | Checks a broken query fails and a **hand-written fixed query** succeeds | **No.** The agent doesn't do the fixing in this test |
| Latency (4.6 ms) | SQLite execution time only | Not agent latency |

**Also:** all 11 saved traces came from the **mock LLM**. The final answers are the mock's scripted text, for example the "42 incidents" sentence. **There is no saved evidence of the agent ever running end-to-end with real Gemini.**

**So the honest claims today:**
- The architecture (MCP tools, ReAct loop with self-correction and loop detection, AST guardrail, read-only engine).
- **10/10 attack queries blocked.**
- **54 automated tests.**

Retired:
- "92% execution accuracy within 2 retries" (no code measures this)
- "100% analytical accuracy"
- "eliminates hallucinations"
- PostgreSQL (it's SQLite)
- Claude API (it's Gemini)

---

## 7. How to talk about it in interviews (honest versions)

**"Walk me through GovAgent."**
> It's a natural-language-to-SQL agent over a council finance and operations database. The model runs a ReAct loop and can only touch data through six MCP tools: schema discovery, table description, sampling, and query execution. Every query goes through a sqlglot AST guardrail that allows a single SELECT, checks tables against an allowlist (handling CTE aliases), scans the tree for any write or admin node, and enforces a row limit. The connection itself is read-only as a second layer. If a query fails, the error goes back into the prompt and the model corrects itself, and I hash tool calls to stop it looping.

**"Why parse SQL instead of trusting the prompt?"**
> Prompts are suggestions; the model can still emit a DELETE. The guardrail is deterministic: if the tree contains a Delete node, it's blocked, every time. In my adversarial set, all 10 attacks were blocked, including multi-statement injection and ATTACH DATABASE.

**"Why MCP?"**
> It decouples the model from the tools. The same server works for my agent, for Claude Desktop, or any MCP host, and the tools have typed, documented interfaces instead of ad-hoc function calls.

**"How did you test an LLM agent?"**
> I made the LLM pluggable. Tests use a mock client with scripted responses, so I can deterministically test the hard paths: self-correction after a bad column, recovery after a guardrail block, loop detection and step-budget exhaustion. That's 54 tests that run in about two seconds with no API cost.

**"How accurate is it?"** (be honest; it turns a weakness into maturity)
> The guardrail and the loop mechanics are tested. End-to-end accuracy with the real model is my next step: running the 30 analytical questions through the agent with Gemini and comparing results with the ground-truth SQL. My current benchmark validates the ground-truth queries and the guardrail, not the model's answers, and I'd rather say that than quote a number I can't back.

**Likely follow-ups:**
- What's ReAct and how does it differ from function calling?
- How would you handle a schema with 500 tables? (Schema retrieval or RAG over the catalog.)
- What about PII? (Column-level allowlists, masking.)
- How would you move to Postgres? (sqlglot dialects, a read-only role, statement timeout.)
- How would you stop prompt injection that arrives inside data values?
- How would you cut cost and latency? (Cache the schema, use smaller models for planning.)

---

## 8. Known weaknesses

| Weakness | Fix |
|---|---|
| Never run end-to-end with real Gemini (all traces are mock) | Add a key, run 10 to 30 real questions, save the traces |
| "Analytical accuracy" doesn't test the agent | New eval mode: question, then agent, then compare its result rows with `ground_truth_sql` rows |
| "Self-correction" metric doesn't test the agent | Feed the agent questions that tend to cause column-name mistakes; count recoveries within 2 retries |
| Guardrail checks tables but not columns | Add a column allowlist (useful for PII) |
| A SQL comment or CTE could hide intent (handled, but untested edge cases) | Add more attack cases: UNION-based, comment tricks, `sqlite_master` inside CTEs |
| `get_table_sample` builds SQL with an f-string | Safe here because of the allowlist check first; mention you'd still route it through the guardrail |
| Root-folder guides are outdated (PostgreSQL, 16 tests, Claude) | This guide replaces them |
| `requires-python >=3.11` while tests ran on 3.10 | Fine; just be consistent |

---

## 9. Learning roadmap (each step unlocks a real resume claim)

1. **Read the guardrail and its tests (1 day).** Run `pytest tests/test_guardrails.py -v`, then write 3 new attack tests yourself. Builds understanding, and the new tests are real.
2. **First real Gemini run (half a day).** Add a key, ask 10 questions in the UI, keep the traces. **Unlocks** "LLM-driven agent tested with Gemini 2.0 Flash".
3. **Real end-to-end eval (2 days).** Run the 30 analytical questions through the agent and compare its results with the ground truth. **Unlocks** an honest "X% end-to-end accuracy".
4. **Measure self-correction properly (1 day).** **Unlocks** "recovered from X of Y SQL errors within 2 retries".
5. **Postgres or BigQuery via sqlglot dialects (1 to 2 days).** Run the same guardrail with `dialect="postgres"` against a Postgres container, or a BigQuery sandbox. **Unlocks** PostgreSQL, BigQuery.
6. **dbt models (1 to 2 days, optional).** Staging and mart models over these tables with dbt tests. **Unlocks** dbt.
7. **Docker + GitHub Actions (1 day).** A container, plus CI running the 54 tests. **Unlocks** Docker, CI/CD.

After each step, update `PROJECT_CATALOG_ANBU.md` section 4.2.

---

## 10. Glossary

- **Agent:** an LLM that repeatedly picks actions (tool calls) until a goal is met.
- **ReAct:** a prompting pattern that alternates Thought, Action and Observation.
- **MCP:** Model Context Protocol, a standard interface for exposing tools and data to LLMs (JSON-RPC 2.0).
- **AST:** abstract syntax tree, the parsed structure of code or SQL.
- **sqlglot:** a Python SQL parser and transpiler that supports many dialects.
- **Allowlist:** only the listed items are allowed; everything else is denied.
- **Defense in depth:** several independent safety layers.
- **Self-correction:** feeding errors back so the model fixes its own output.
- **Mock LLM:** a fake model with scripted replies, used for deterministic tests.
- **Golden benchmark:** hand-labelled test cases with expected results.
