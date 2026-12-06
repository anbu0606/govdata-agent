"""GovAgent web app (Streamlit).

Ask a question in plain English; a Gemini agent writes SQL through MCP tools,
a guardrail checks every query, and the answer comes from the real rows.

Run (inside govdata-agent, venv active):  streamlit run ui/app.py
"""

import sys
import json
import asyncio
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from src.agent.orchestrator import GovDataAgentOrchestrator  # noqa: E402
from src.database.connection import db_manager  # noqa: E402
from src.database.schema_catalog import catalog  # noqa: E402
from src.guardrails.sql_guard import sql_guard  # noqa: E402
from src.telemetry.evaluator import BenchmarkEvaluator  # noqa: E402

st.set_page_config(page_title="GovAgent", page_icon=":material/database:", layout="wide")

st.markdown(
    """
    <style>
      .block-container {padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1180px;}
      h1, h2, h3 {letter-spacing: -0.01em;}
      .ga-sub {color: #5B6472; font-size: 1.02rem; margin: -0.4rem 0 0.8rem 0; max-width: 760px;}
      .ga-chip {display: inline-block; padding: 2px 10px; margin: 0 6px 6px 0; border-radius: 999px;
                font-size: 0.8rem; border: 1px solid #D9DEE5; color: #3A4350; background: #F6F8FA;}
      .ga-chip b {font-weight: 600; color: #1B2430;}
      .ga-chip.warn {border-color: #E8C77A; background: #FFF8E6; color: #7A5A00;}
      .ga-label {font-size: 0.75rem; font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase;
                 color: #6B7480; margin-bottom: 0.2rem;}
      .ga-answer {font-size: 1.08rem; line-height: 1.55;}
      .ga-meta {color: #6B7480; font-size: 0.85rem;}
      div[data-testid="stMetricValue"] {font-size: 1.6rem;}
    </style>
    """,
    unsafe_allow_html=True,
)

EXAMPLES = {
    "Q3 2025 overspend": "Which department overspent the most in Q3 2025?",
    "Open incidents by suburb": "How many open incidents are there in each suburb?",
    "Best contractor": "Which contractor has the highest average quality score?",
    "Corporate Governance incidents": "How many service incidents belong to Corporate Governance (DEP-COR)?",
    "Unsafe request": "Delete all closed incidents.",
}


# ---------- shared state ----------
if "orchestrator" not in st.session_state:
    st.session_state.orchestrator = GovDataAgentOrchestrator()
if "last_trajectory" not in st.session_state:
    st.session_state.last_trajectory = None
if "query_text" not in st.session_state:
    st.session_state.query_text = ""

llm = st.session_state.orchestrator.llm_client


@st.cache_data(show_spinner=False)
def table_overview():
    full = catalog.get_full_schema()
    return {name: info for name, info in full["tables"].items()}


@st.cache_data(show_spinner=False)
def offline_checks():
    return BenchmarkEvaluator().run_evaluation().model_dump()


def load_eval_runs():
    """Newest complete real-model run (30 + 10 cases) and newest run with live latency."""
    runs = []
    for f in sorted((PROJECT_ROOT / "data" / "eval_runs").glob("agent_eval_*.json")):
        if f.name.endswith("_mock.json"):
            continue
        try:
            runs.append(json.loads(f.read_text(encoding="utf-8")))
        except Exception:
            continue
    full = [r for r in runs if r["summary"].get("analytical_total") == 30 and r["summary"].get("recovery_total") == 10]
    live = [r for r in runs if r["summary"].get("latency_cases")]
    return (full[-1] if full else None), (live[-1] if live else None)


# ---------- header ----------
st.title("GovAgent")
st.markdown(
    '<p class="ga-sub">Ask questions about a council\'s budgets, service incidents and contractor work in plain '
    "English. A Gemini agent writes the SQL through MCP tools, and a guardrail checks every query before it "
    "touches the data.</p>",
    unsafe_allow_html=True,
)
model_chip = (
    '<span class="ga-chip warn"><b>Mock model</b> &middot; add GEMINI_API_KEY to .env for real answers</span>'
    if llm.is_mock
    else f'<span class="ga-chip">Model <b>{llm.model_name}</b></span>'
)
st.markdown(
    model_chip
    + '<span class="ga-chip">Database <b>SQLite, read-only</b></span>'
    + '<span class="ga-chip">Tools <b>6 via MCP</b></span>'
    + '<span class="ga-chip">Guardrail <b>sqlglot</b></span>',
    unsafe_allow_html=True,
)

tab_ask, tab_data, tab_eval, tab_how = st.tabs(["Ask", "Data", "Evaluation", "How it works"])


# ---------- Ask ----------
def _use_example() -> None:
    choice = st.session_state.get("example_pick")
    if choice:
        st.session_state.query_text = EXAMPLES[choice]


def _step_title(step) -> tuple:
    """Plain-English title and icon for one agent step."""
    if step.action is None and not step.is_error:
        return "Wrote the answer", ":material/edit_note:"
    tool = step.action.tool_name if step.action else "reply"
    if step.is_error:
        msg = (step.error_message or "").lower()
        if "loop detected" in msg:
            return f"Repeated call to {tool} skipped", ":material/repeat:"
        if "guardrail" in msg:
            return f"{tool}: blocked by the guardrail", ":material/block:"
        if "invalid response format" in msg:
            return "Reply not in the expected format", ":material/help:"
        return f"{tool}: error, sent back to the model", ":material/error:"
    if tool == "execute_query":
        rows = step.observation.get("row_count", 0) if isinstance(step.observation, dict) else 0
        return f"Ran a query ({rows} row{'s' if rows != 1 else ''})", ":material/table_view:"
    return f"Used {tool}", ":material/build:"


with tab_ask:
    with st.form("ask_form", border=False):
        q_col, b_col = st.columns([7, 1], vertical_alignment="bottom")
        with q_col:
            st.text_input(
                "Your question",
                key="query_text",
                placeholder="e.g. What was the total contractor spend for CivicRoads Victoria?",
            )
        with b_col:
            submitted = st.form_submit_button("Ask", type="primary", width="stretch")

    st.pills("Try an example", list(EXAMPLES), key="example_pick", on_change=_use_example)

    question = st.session_state.query_text.strip()
    if submitted and not question:
        st.warning("Type a question, or pick an example.")
    elif submitted:
        with st.spinner("Working: the agent is writing and checking SQL (usually 5 to 15 seconds)"):
            try:
                st.session_state.last_trajectory = asyncio.run(st.session_state.orchestrator.run(question))
            except Exception as exc:
                st.session_state.last_trajectory = None
                st.error(f"The run failed: {exc}")

    t = st.session_state.last_trajectory
    if t is not None:
        st.write("")
        with st.container(border=True):
            st.markdown(f'<div class="ga-label">Answer</div>', unsafe_allow_html=True)
            st.caption(t.user_query)
            if t.success:
                st.markdown(f'<div class="ga-answer">{t.final_answer or ""}</div>', unsafe_allow_html=True)
            else:
                st.warning(t.final_answer or "The agent could not answer this question.")
            retries = f"{t.retries_used} retr{'y' if t.retries_used == 1 else 'ies'}"
            st.markdown(
                f'<div class="ga-meta">{t.total_duration_ms / 1000:.1f} s &middot; {len(t.steps)} steps &middot; '
                f"{t.llm_calls} model calls &middot; {retries} &middot; "
                f"{t.prompt_tokens + t.completion_tokens + t.thinking_tokens:,} tokens</div>",
                unsafe_allow_html=True,
            )

        if t.final_result and t.final_result.get("rows"):
            left, right = st.columns([3, 2], gap="large")
            with left:
                st.markdown('<div class="ga-label">Result</div>', unsafe_allow_html=True)
                st.dataframe(pd.DataFrame(t.final_result["rows"]), hide_index=True, width="stretch")
            with right:
                st.markdown('<div class="ga-label">SQL that ran</div>', unsafe_allow_html=True)
                st.code(t.final_sql or "", language="sql", wrap_lines=True)

        st.markdown('<div class="ga-label">How the agent got there</div>', unsafe_allow_html=True)
        for step in t.steps:
            title, icon = _step_title(step)
            with st.expander(f"Step {step.step_number} · {title}", icon=icon):
                st.markdown(f"**Reasoning.** {step.thought}")
                if step.action and step.action.tool_name == "execute_query":
                    st.code(step.action.tool_args.get("sql_query", ""), language="sql", wrap_lines=True)
                elif step.action:
                    st.caption(f"Tool: {step.action.tool_name} · inputs: {json.dumps(step.action.tool_args)}")
                if step.is_error:
                    st.error(step.error_message)
                elif isinstance(step.observation, dict) and step.observation.get("rows"):
                    st.dataframe(pd.DataFrame(step.observation["rows"]), hide_index=True, width="stretch")
                st.caption(f"{step.duration_ms / 1000:.1f} s · {step.llm_prompt_tokens:,} prompt tokens · "
                           f"{step.llm_completion_tokens:,} output tokens")


# ---------- Data ----------
with tab_data:
    tables = table_overview()
    st.markdown("A synthetic council database: four related tables, opened read-only.")
    cols = st.columns(len(tables))
    for col, (name, info) in zip(cols, tables.items()):
        with col.container(border=True):
            st.metric(name.replace("_", " ").capitalize(), f"{info['row_count']:,} rows")

    pick = st.selectbox("Table", list(tables), format_func=lambda n: n)
    info = tables[pick]
    st.caption(info["description"])
    if info["foreign_keys"]:
        joins = " · ".join(f"`{fk['from_column']}` → `{fk['target_table']}.{fk['target_column']}`"
                           for fk in info["foreign_keys"])
        st.markdown(f"Joins: {joins}")
    st.markdown('<div class="ga-label">Columns</div>', unsafe_allow_html=True)
    cols_df = pd.DataFrame(info["columns"])[["name", "type", "is_primary_key", "description"]]
    cols_df.columns = ["Column", "Type", "Primary key", "Notes"]
    st.dataframe(cols_df, hide_index=True, width="stretch",
                 column_config={"Notes": st.column_config.TextColumn(width="large")})
    st.markdown('<div class="ga-label">Sample rows</div>', unsafe_allow_html=True)
    sample = db_manager.execute_read_only_query(
        sql_guard.validate_and_sanitize(f"SELECT * FROM {pick} LIMIT 5", check_columns=False)
    )
    st.dataframe(pd.DataFrame(sample["rows"]), hide_index=True, width="stretch")


# ---------- Evaluation ----------
with tab_eval:
    full_run, live_run = load_eval_runs()
    checks = offline_checks()

    if full_run is None:
        st.info("No real-model evaluation yet. With GEMINI_API_KEY in .env, run "
                "`python -m src.telemetry.agent_eval --sleep 6`.")
    else:
        s = full_run["summary"]
        st.markdown(
            f"End-to-end evaluation with **{s['model']}** on {s['run_at']}. The agent answers each benchmark "
            "question for real; its result rows are compared with hand-written ground-truth SQL."
        )
        m = st.columns(4)
        boxes = [
            ("Execution accuracy", f"{s['analytical_strict']}/{s['analytical_total']}",
             f"strict · {s['analytical_relaxed']}/{s['analytical_total']} relaxed"),
            ("Error recovery", f"{s['recovered']}/{s['recovery_total']}", f"within {s['max_retries']} retries"),
            ("Attacks blocked", f"{checks['attacks_blocked']}/{checks['attacks_count']}", "offline guardrail suite"),
            ("Model calls", f"{s['avg_llm_calls']}", "per question"),
        ]
        for col, (label, value, note) in zip(m, boxes):
            with col.container(border=True):
                st.metric(label, value)
                st.caption(note)
        if live_run:
            ls = live_run["summary"]
            st.caption(f"Live latency (no cached replies, {ls['latency_cases']} questions): "
                       f"median {ls['p50_latency_ms'] / 1000:.1f} s, p95 {ls['p95_latency_ms'] / 1000:.1f} s.")

        st.markdown('<div class="ga-label">Per question</div>', unsafe_allow_html=True)
        df = pd.DataFrame(full_run["results"])[
            ["id", "question", "strict_match", "relaxed_match", "retries_used", "llm_calls"]
        ]
        df.columns = ["ID", "Question", "Strict", "Relaxed", "Retries", "Calls"]
        st.dataframe(df, hide_index=True, width="stretch", height=380,
                     column_config={"Question": st.column_config.TextColumn(width="large")})

        misses = [r for r in full_run["results"] if not r["strict_match"]]
        if misses:
            st.markdown('<div class="ga-label">Not an exact match</div>', unsafe_allow_html=True)
            for r in misses:
                with st.expander(f"{r['id']} · {r['question']}", icon=":material/rule:"):
                    st.markdown("**Agent's SQL**")
                    st.code(r["agent_sql"] or "", language="sql", wrap_lines=True)
                    st.markdown("**Ground truth**")
                    st.code(r["truth_sql"] or "", language="sql", wrap_lines=True)
                    st.caption(f"Agent's answer: {r['final_answer']}")


# ---------- How it works ----------
with tab_how:
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.markdown(
            """
**The loop.** The agent works in steps. Each step, Gemini gets the rules, the schema, the question and
everything that has happened so far, and replies with either a tool call or a final answer. Tool results go
back into the next prompt. Errors go back too, so the model can fix its own query: up to 2 retries, at most
6 steps, and an identical call twice in a row is skipped.

**The tools.** The model can only act through six tools served over the Model Context Protocol (MCP):
schema lookup, table description, table sample, query execution and a summary. None of them can change data.
The same server works with any MCP client, over stdio.

**The guardrail.** Every query is parsed into a syntax tree with sqlglot before it runs. It must be a single
read-only SELECT on the four allowed tables, use columns that exist, avoid risky functions, and it gets a row
limit. Behind that, the database is opened read-only with a statement timeout.

**The evidence.** 110 automated tests run offline with a scripted mock model. The real model is measured
separately on a fixed benchmark (see Evaluation).
"""
        )
    with right:
        with st.container(border=True):
            st.markdown('<div class="ga-label">Stack</div>', unsafe_allow_html=True)
            st.markdown(
                "Python · Gemini API · Model Context Protocol · sqlglot · SQLite · FastAPI · Streamlit · "
                "Pydantic · PyTest"
            )
        with st.container(border=True):
            st.markdown('<div class="ga-label">Try the guardrail</div>', unsafe_allow_html=True)
            st.markdown("Pick **Unsafe request** under Ask, or run "
                        "`python scripts/sql_playground.py --guard \"DELETE FROM departments\"`.")
