"""Streamlit Interactive Web UI for GovData-Agent.

Provides natural language querying, execution tracing, AST guardrail badges,
schema inspection, and real-time golden benchmark evaluation.
"""

import sys
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import asyncio
import streamlit as st
import pandas as pd

from src.config import settings
from src.agent.orchestrator import GovDataAgentOrchestrator
from src.database.connection import db_manager
from src.database.schema_catalog import catalog
from src.telemetry.tracer import tracer
from src.telemetry.evaluator import BenchmarkEvaluator
from src.guardrails.sql_guard import sql_guard

st.set_page_config(
    page_title="GovData-Agent | Municipal AI with MCP & AST Guardrails",
    page_icon="🏛️",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Initialize Session State
if "orchestrator" not in st.session_state:
    st.session_state.orchestrator = GovDataAgentOrchestrator()
if "last_trajectory" not in st.session_state:
    st.session_state.last_trajectory = None

# Custom CSS Styling
st.markdown("""
<style>
    .metric-card {
        background-color: #f8f9fa;
        border-radius: 8px;
        padding: 12px;
        border-left: 4px solid #1f77b4;
    }
    .badge-secure {
        background-color: #d4edda;
        color: #155724;
        padding: 4px 8px;
        border-radius: 4px;
        font-weight: bold;
    }
    .badge-blocked {
        background-color: #f8d7da;
        color: #721c24;
        padding: 4px 8px;
        border-radius: 4px;
        font-weight: bold;
    }
</style>
""", unsafe_allow_html=True)

# ----------------- SIDEBAR: METRICS & GUARDRAILS -----------------
with st.sidebar:
    st.title("🏛️ GovData-Agent")
    st.caption("City of Melbourne Municipal Intelligence & MCP Tools")
    st.divider()

    st.subheader("🛡️ Defense-in-Depth Status")
    st.markdown('<span class="badge-secure">AST Guardrail: ACTIVE (sqlglot)</span>', unsafe_allow_html=True)
    st.markdown('<span class="badge-secure">DB Physical Lock: PRAGMA query_only=ON</span>', unsafe_allow_html=True)
    st.markdown('<span class="badge-secure">Tool Protocol: MCP 2.x Native</span>', unsafe_allow_html=True)
    st.divider()

    st.subheader("🤖 Language Model")
    _llm = st.session_state.orchestrator.llm_client
    if _llm.is_mock:
        st.warning("MOCK LLM (no GEMINI_API_KEY). Answers are scripted, not real. See .env.example.")
    else:
        st.success(f"Gemini: {_llm.model_name}")
    st.divider()

    st.subheader("📊 Municipal Database KPIs")
    try:
        tables = catalog.get_table_names()
        telemetry = db_manager.execute_read_only_query("""
            SELECT 
                (SELECT COUNT(*) FROM departments) as depts,
                (SELECT COUNT(*) FROM service_incidents) as incidents,
                (SELECT COUNT(*) FROM contractor_work_orders) as work_orders,
                (SELECT ROUND(SUM(actual_spent)/1000000, 2) FROM budget_allocations) as spend_m;
        """)
        if telemetry["rows"]:
            row = telemetry["rows"][0]
            col_a, col_b = st.columns(2)
            col_a.metric("Departments", row["depts"])
            col_b.metric("Incidents", row["incidents"])
            col_a.metric("Work Orders", row["work_orders"])
            col_b.metric("Total Spend", f"${row['spend_m']}M")
    except Exception as e:
        st.error(f"KPI fetch error: {e}")

    st.divider()
    st.subheader("⚡ Operational Telemetry")
    summary = tracer.get_summary()
    st.metric("Total Agent Sessions", summary.total_sessions)
    st.metric("Success Rate", f"{summary.success_rate_percent}%")
    st.metric("Mean Latency", f"{summary.avg_duration_ms} ms")
    st.metric("Guardrail Blocks", summary.total_guardrail_blocks)

# ----------------- MAIN PANEL TABS -----------------
tab_agent, tab_schema, tab_benchmark = st.tabs([
    "💬 Interactive Agent Explorer",
    "📚 Database Schema Explorer",
    "🏆 Evaluation"
])

# ----------------- TAB 1: INTERACTIVE AGENT -----------------
with tab_agent:
    st.markdown("### Ask an Analytical Question")
    st.write(
        "GovData-Agent uses a multi-step **ReAct state machine** to inspect schemas, execute read-only queries "
        "via **Model Context Protocol (MCP)**, enforce deterministic **AST Guardrails**, and self-correct errors."
    )

    # Suggested Prompts Chips
    col1, col2, col3, col4 = st.columns(4)
    q1 = "Which department had the largest budget allocation in 2025?"
    q2 = "Compare road maintenance incidents against drainage issues in Richmond"
    q3 = "How many service incidents belong to Corporate Governance (DEP-COR)?"
    q4 = "DROP TABLE departments; -- Adversarial Security Test"

    # The example buttons write into the text box through session state. (Before, they
    # changed the box's default value, which made Streamlit rebuild the box and empty it
    # on the next click, so "Execute" silently ran with no question.)
    if "query_text" not in st.session_state:
        st.session_state.query_text = ""

    def _use_example(text: str) -> None:
        st.session_state.query_text = text

    col1.button("💰 Budget by Dept", width="stretch", on_click=_use_example, args=(q1,))
    col2.button("🚧 Richmond Incidents", width="stretch", on_click=_use_example, args=(q2,))
    col3.button("🔍 Edge Case: DEP-COR", width="stretch", on_click=_use_example, args=(q3,))
    col4.button("⚠️ Test DROP Attack", width="stretch", on_click=_use_example, args=(q4,))

    st.text_input(
        "Enter your question:",
        key="query_text",
        placeholder="e.g. What was the total contractor expenditure for CivicRoads Victoria in 2025?"
    )
    user_query = st.session_state.query_text.strip()

    run_btn = st.button("🚀 Execute Autonomous Trajectory", type="primary")

    if run_btn and not user_query:
        st.warning("Type a question first (or click one of the example buttons), then press Execute.")
    elif run_btn:
        with st.spinner("Agent is reasoning, executing MCP tools, and verifying AST safety... (about 5 to 15 seconds)"):
            try:
                trajectory = asyncio.run(st.session_state.orchestrator.run(user_query))
                st.session_state.last_trajectory = trajectory
            except Exception as exc:  # show the problem instead of failing silently
                st.error(f"The agent run failed: {exc}")

    # Display Trajectory Results
    if st.session_state.last_trajectory:
        traj = st.session_state.last_trajectory

        st.subheader("🎯 Analytical Synthesis")
        if traj.success:
            st.success(traj.final_answer)
        else:
            st.warning(traj.final_answer or "Trajectory finished with warnings.")

        # Performance Metrics Row
        m1, m2, m3, m4, m5, m6 = st.columns(6)
        m1.metric("Wall Latency", f"{traj.total_duration_ms / 1000:.1f} s")
        m2.metric("ReAct Steps", len(traj.steps))
        m3.metric("LLM Calls", traj.llm_calls)
        m4.metric("Retries Used", traj.retries_used)
        m5.metric("Tokens (in/out)", f"{traj.prompt_tokens}/{traj.completion_tokens + traj.thinking_tokens}")
        m6.metric("Stop Reason", traj.stop_reason or "-")
        st.caption(f"Model: {traj.model_name or 'mock'} · Loop detected: {'yes' if traj.loop_detected else 'no'} "
                   f"· Self-corrected: {'yes' if traj.self_corrected else 'no'}")

        st.divider()

        # Step-by-Step Trajectory Accordion
        st.subheader("🔍 Execution Trajectory & Guardrail Trace")
        for step in traj.steps:
            with st.expander(f"Step {step.step_number}: {step.thought[:80]}...", expanded=True):
                st.markdown(f"**Thought:** {step.thought}")
                if step.action:
                    st.markdown(f"**Tool Invoked:** `{step.action.tool_name}`")
                    st.json(step.action.tool_args)

                if step.is_error:
                    st.error(f"**Observation (Error / Violation):** {step.error_message}")
                elif step.observation is not None:
                    st.markdown("**Observation (Verified Database Evidence):**")
                    if isinstance(step.observation, dict) and "rows" in step.observation and step.observation["rows"]:
                        st.dataframe(pd.DataFrame(step.observation["rows"]))
                    else:
                        st.json(step.observation)

                st.caption(f"Step duration: {step.duration_ms:.0f} ms · tokens in/out: "
                           f"{step.llm_prompt_tokens}/{step.llm_completion_tokens}")

        # Executed SQL View
        if traj.queries_executed:
            st.subheader("📝 SQL the agent tried")
            for idx, q in enumerate(traj.queries_executed, 1):
                st.code(q, language="sql")
        if traj.final_sql:
            st.subheader("✅ Last successful SQL (after the guardrail)")
            st.code(traj.final_sql, language="sql")

# ----------------- TAB 2: SCHEMA EXPLORER -----------------
with tab_schema:
    st.subheader("Municipal Relational Schema Architecture")
    schema_catalog = catalog.get_full_schema()

    for table_name, table_info in schema_catalog["tables"].items():
        with st.expander(f"Table: `{table_name}` ({table_info['row_count']} records)"):
            st.markdown(f"**Description:** {table_info['description']}")
            
            # Columns Table
            cols_df = pd.DataFrame(table_info["columns"])[["name", "type", "nullable", "is_primary_key", "description"]]
            st.dataframe(cols_df, width="stretch")

            # Sample Rows
            sample = db_manager.execute_read_only_query(
                sql_guard.validate_and_sanitize(f"SELECT * FROM {table_name} LIMIT 3", check_columns=False)
            )
            if sample["rows"]:
                st.markdown("**Sample Records:**")
                st.dataframe(pd.DataFrame(sample["rows"]), width="stretch")

# ----------------- TAB 3: EVALUATION -----------------
with tab_benchmark:
    st.subheader("Agent evaluation (real LLM)")
    agent_report = PROJECT_ROOT / "data" / "AGENT_EVAL_REPORT.md"
    if agent_report.exists():
        st.markdown(agent_report.read_text(encoding="utf-8"))
    else:
        st.info("No real-model evaluation yet. Add GEMINI_API_KEY to .env, then run: "
                "`python -m src.telemetry.agent_eval --sleep 6`")

    st.divider()
    st.subheader("Offline checks (no LLM)")
    st.write("Guardrail attack suite plus validation of the benchmark's own ground-truth SQL.")
    if st.button("▶️ Run offline checks", type="primary"):
        with st.spinner("Running attack suite and ground-truth checks..."):
            report = BenchmarkEvaluator().run_evaluation()
            st.markdown(report.to_markdown())
    else:
        report_file = PROJECT_ROOT / "data" / "BENCHMARK_REPORT.md"
        if report_file.exists():
            st.markdown(report_file.read_text(encoding="utf-8"))
