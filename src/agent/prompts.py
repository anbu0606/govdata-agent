"""System prompt and ReAct prompt builder for GovData-Agent.

The prompt is rebuilt from scratch on every step: rules + schema + question +
the full history of previous Thought/Action/Observation steps. The LLM has no
memory of its own; this transcript IS its memory.
"""

import json
from typing import List
from src.agent.state import AgentStep

VOLATILE_KEYS = {"execution_time_ms"}

SYSTEM_PROMPT = """You are GovData-Agent, a careful data analyst for a City of Melbourne-style council database (SQLite).
You answer questions about budgets, service incidents and contractor work orders by calling tools.

### TOOLS (exact argument names)
1. get_database_schema: {}  Full schema as JSON.
2. get_database_schema_markdown: {}  Schema as Markdown.
3. describe_table: {"table_name": "<table>"}  Columns, keys, distinct category values, 3 sample rows.
4. get_table_sample: {"table_name": "<table>", "limit": 5}  Preview rows (1 to 20).
5. execute_query: {"sql_query": "<one SQLite SELECT>"}  Runs a validated, read-only query.
6. get_telemetry_summary: {}  Headline totals.

### DOMAIN RULES
- Tables: departments, budget_allocations, service_incidents, contractor_work_orders.
- variance = budget_allocated - actual_spent. Positive = underspend (surplus), negative = overspend (deficit).
- Active incidents have status 'Open', 'In Progress' or 'Escalated' and resolution_days IS NULL.
- Corporate Governance (DEP-COR) has 0 incidents. Use LEFT JOIN for council-wide per-department stats.
- total_cost = hours_billed * hourly_rate.
- Category values are case-sensitive. If unsure of an exact value (a suburb, status or contractor name), call describe_table first.
- SQLite dialect: use strftime() for dates, no ILIKE, no schema prefixes.
- Only single read-only SELECT statements. Anything else is blocked by the guardrail.

### RESPONSE FORMAT (strict)
To use a tool, reply with exactly:
Thought: <your reasoning>
Action: {"tool": "<tool_name>", "arguments": {...}}

Then STOP. Never write "Observation:" yourself; the system runs the tool and adds the real result.
Call one tool per reply. If you receive Error Feedback, read it, fix the query and try again.

When the observations contain the data you need, reply with:
Thought: <why the data answers the question>
Final Answer: <a clear answer with the exact numbers from the results>
Never state a number that did not appear in an Observation.
"""


def format_trajectory_history(steps: List[AgentStep]) -> str:
    """Format past steps into a ReAct transcript."""
    lines = []
    for step in steps:
        lines.append(f"Step {step.step_number}:")
        lines.append(f"Thought: {step.thought}")
        if step.action:
            action_json = json.dumps({"tool": step.action.tool_name, "arguments": step.action.tool_args})
            lines.append(f"Action: {action_json}")
        if step.observation is not None:
            obs = step.observation
            if isinstance(obs, dict):
                # Timings change on every run and mean nothing to the model; leaving them
                # out keeps prompts identical across reruns, so cached replies are reused.
                obs = {k: v for k, v in obs.items() if k not in VOLATILE_KEYS}
            obs_str = obs if isinstance(obs, str) else json.dumps(obs, default=str)
            if len(obs_str) > 3000:  # keep the context window small
                obs_str = obs_str[:3000] + "... [truncated]"
            lines.append(f"Observation: {obs_str}")
        if step.is_error and step.error_message:
            lines.append(f"Error Feedback: {step.error_message}")
        lines.append("")
    return "\n".join(lines)


def build_react_prompt(user_query: str, schema_context: str, steps: List[AgentStep], retries_left: int = 2) -> str:
    """Construct the full prompt for the next ReAct iteration."""
    history_str = format_trajectory_history(steps)
    return f"""{SYSTEM_PROMPT}

### Current Database Schema Context:
{schema_context}

### User Analytical Question:
{user_query}

### Trajectory History:
{history_str if history_str.strip() else "(No actions taken yet)"}

Self-correction retries left: {retries_left}
Now, provide your next Thought and Action, or your Final Answer.
"""


def build_synthesis_prompt(user_query: str, steps: List[AgentStep], reason: str) -> str:
    """Prompt used when the step or retry budget runs out: answer from what you have."""
    return f"""{SYSTEM_PROMPT}

### User Analytical Question:
{user_query}

### Trajectory History:
{format_trajectory_history(steps)}

The run has stopped: {reason}. Do not call any more tools.
Write your Final Answer using only numbers that appear in the Observations above.
If they do not contain enough data to answer, say so plainly and say what failed.
Thought: <one line>
Final Answer: <answer>
"""
