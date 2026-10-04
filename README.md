# GovData-Agent: Autonomous Data Agent with MCP & AST Guardrails

An enterprise-grade autonomous data agent built for municipal financial expenditure and public operations analytics, powered by the **Model Context Protocol (MCP)**, **Deterministic AST Guardrails (`sqlglot`)**, and **Gemini 2.0 Flash**.

> 📘 **Master Resume & Interview Preparation Guide:** For full A to Z conceptual explanations, resume bullets, and interview Q&A drills, see [GOVDATA_AGENT_RESUME_AND_INTERVIEW_MASTER_GUIDE.md](../GOVDATA_AGENT_RESUME_AND_INTERVIEW_MASTER_GUIDE.md).

```
                        [ User Analytical Request ]
               "What was the total expenditure for Q3 2025 
                  on road maintenance vs park services?"
                                  │
                                  ▼
                  ┌───────────────────────────────┐
                  │    Agent Orchestrator Loop    │
                  │  - ReAct Trajectory (5 steps) │
                  │  - Dynamic Tool Invocation    │
                  │  - Self-Correction on Error   │
                  └───────────────┬───────────────┘
                                  │
                    1. Tool Call  │  4. Observation / Result
                                  ▼
                  ┌───────────────────────────────┐
                  │    Model Context Protocol     │
                  │         (MCP Server)          │
                  │  • get_database_schema        │
                  │  • describe_table             │
                  │  • get_table_sample           │
                  │  • execute_query              │
                  │  • get_telemetry_summary      │
                  └───────────────┬───────────────┘
                                  │
                                  ▼
                  ┌───────────────────────────────┐
                  │    Deterministic Guardrail    │
                  │       (AST via sqlglot)       │
                  │  [X] Block DROP/DELETE/INSERT │
                  │  [X] Strict Table Allowlist   │
                  │  [X] Enforce LIMIT 100        │
                  └───────────────┬───────────────┘
                                  │ 3. Defense-in-Depth Execution
                                  ▼
                  ┌───────────────────────────────┐
                  │  Municipal Database Sandbox   │
                  │  (SQLite PRAGMA query_only)   │
                  └───────────────────────────────┘
```

---

## Key Features

1. **Model Context Protocol (MCP) Native:**
   - Standardized JSON-RPC 2.0 tool interface using modern `mcp>=2.2.0` (`MCPServer`).
   - Clean decoupling of the language model from database execution engines.
   - Dynamic schema discovery, table inspection, and analytical query execution.

2. **Defense-in-Depth Security:**
   - **Layer 1 (AST Guardrails):** Deterministic SQL syntax tree inspection blocking mutations and enforcing row caps.
   - **Layer 2 (Database Engine Enforcement):** `PRAGMA query_only = ON;` and URI read-only connection strings physically prohibiting write operations at the SQLite engine level.

3. **Enterprise Municipal Open Data Architecture:**
   - **`departments`**: Municipal divisions and business units (`DEP-ENG`, `DEP-ENV`, `DEP-WST`, etc.).
   - **`budget_allocations`**: Quarterly budgets, actual expenditures, and budget variances ($2024 - 2026$).
   - **`service_incidents`**: Public works and maintenance incidents across Melbourne suburbs with severity ratings and resolution timeframes.
   - **`contractor_work_orders`**: Procurement records, contractor billing rates, hours, and quality inspections.

4. **Engineered Analytical Edge Cases:**
   - Nullable `resolution_days` and `completion_date` on active/unresolved incidents.
   - Dedicated zero-incident department (`DEP-COR`) to test outer join precision.
   - Extreme storm-induced budget overspends in Q3 2025 across drainage and engineering departments.

---

## Directory Structure

```
govdata-agent/
├── pyproject.toml              # Build config and pytest specifications
├── requirements.txt            # Python dependencies
├── .env.example                # Environment variable templates
├── data/
│   ├── schema.sql              # Relational schema DDL with analytical indexes
│   ├── seed_data.py            # Deterministic municipal seed generator
│   └── govdata.db              # SQLite relational database (auto-generated)
├── src/
│   ├── config.py               # Pydantic v2 application settings
│   ├── database/
│   │   ├── connection.py       # Read-only connection manager & telemetry
│   │   └── schema_catalog.py   # Semantic catalog with business domain annotations
│   ├── mcp_server/
│   │   ├── server.py           # FastMCP / MCPServer tool definitions
│   │   └── client.py           # Unified local MCP client interface
│   ├── guardrails/             # Deterministic AST safety engine (Phase 2)
│   ├── agent/                  # Stateful ReAct loop & self-correction (Phase 3)
│   ├── api/                    # FastAPI endpoints (Phase 6)
│   └── telemetry/              # Step tracing & cost accounting (Phase 4)
└── tests/
    ├── conftest.py             # Test fixtures with isolated sandbox DB
    ├── test_schema_and_seed.py # Schema integrity and edge-case verification
    └── test_mcp_server.py      # MCP tool suite tests
```

---

## Quickstart & Verification

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

### 2. Generate Seed Database
```bash
python data/seed_data.py
```

### 3. Run Automated Tests (All 54 Unit, Guardrail, ReAct & Benchmark Tests)
```bash
pytest tests -v
```

### 4. Run 50-Query Golden Benchmark
```bash
python -m src.telemetry.evaluator
```

### 5. Launch FastAPI REST Service
```bash
python -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000
```
- Interactive Swagger API docs: `http://127.0.0.1:8000/docs`
- Health check: `http://127.0.0.1:8000/v1/health`
- Agent query: `POST http://127.0.0.1:8000/v1/agent/query`

### 6. Launch Interactive Streamlit Dashboard
```bash
streamlit run ui/app.py
```
- Interactive web explorer at `http://localhost:8501`
- Includes ReAct trajectory accordions, SQL viewer, schema explorer, and live benchmark reports.

### 7. Run MCP Server (stdio transport)
```bash
python -m src.mcp_server.server
```
