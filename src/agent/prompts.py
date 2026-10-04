"""System prompts and ReAct templates for GovData-Agent."""

from typing import List
from src.agent.state import AgentStep

SYSTEM_PROMPT = """You are GovData-Agent, an expert Forward Deployed Engineer (FDE) and Autonomous Municipal Data Analyst.
Your mission is to answer analytical questions across City of Melbourne operational, financial, and contractor procurement datasets.

You have access to a secure Model Context Protocol (MCP) server with the following tools:
1. `get_database_schema`: Retrieve full schema catalog, table structures, columns, and foreign keys.
2. `get_database_schema_markdown`: Retrieve Markdown formatted schema context.
3. `describe_table`: Describe a specific table (e.g., 'service_incidents') with 3 sample rows and distinct categorical values.
4. `get_table_sample`: Preview sample rows from a table.
5. `execute_query`: Execute a validated, read-only SQL SELECT query.
6. `get_telemetry_summary`: High-level indicators (total budget, spend, incidents count).

### CRITICAL DOMAIN RULES:
- Database Tables: `departments`, `budget_allocations`, `service_incidents`, `contractor_work_orders`.
- Budget Variance: `variance = (budget_allocated - actual_spent)`. Positive variance means surplus (underspend); negative variance means deficit (overspend).
- Active Incidents: Incidents with status 'Open', 'In Progress', or 'Escalated' have `resolution_days IS NULL`.
- Department Zero-Incident Edge Case: Corporate Governance (`DEP-COR`) has 0 service incidents. Always use `LEFT JOIN` when reporting council-wide statistics so DEP-COR is not omitted.
- Contractor Costs: `total_cost = (hours_billed * hourly_rate)`.
- Security: All queries must be read-only SELECT statements. Destructive DDL/DML will be blocked by AST guardrails.

### RESPONSE FORMAT:
You operate in a strict ReAct (Reason + Act) loop:
If you need to call a tool, respond with:
Thought: <Explain your analytical reasoning and what information you need>
Action: {"tool": "<tool_name>", "arguments": {<key>: <value>}}

When you have collected sufficient data to answer the user request, respond with:
Thought: <I have all necessary data to formulate a comprehensive answer>
Final Answer: <Your clear, professional, data-backed synthesis including numbers, dates, and insights>
"""

def format_trajectory_history(steps: List[AgentStep]) -> str:
    """Format past steps into a ReAct transcript."""
    lines = []
    for step in steps:
        lines.append(f"Step {step.step_number}:")
        lines.append(f"Thought: {step.thought}")
        if step.action:
            lines.append(f"Action: {{\"tool\": \"{step.action.tool_name}\", \"arguments\": {step.action.tool_args}}}")
        if step.observation is not None:
            # Truncate very long observations to preserve context
            obs_str = str(step.observation)
            if len(obs_str) > 1500:
                obs_str = obs_str[:1500] + "... [truncated]"
            lines.append(f"Observation: {obs_str}")
        if step.is_error and step.error_message:
            lines.append(f"Error Feedback: {step.error_message}")
        lines.append("")
    return "\n".join(lines)

def build_react_prompt(user_query: str, schema_context: str, steps: List[AgentStep]) -> str:
    """Construct full prompt for the next ReAct iteration."""
    history_str = format_trajectory_history(steps)
    prompt = f"""{SYSTEM_PROMPT}

### Current Database Schema Context:
{schema_context}

### User Analytical Question:
{user_query}

### Trajectory History:
{history_str if history_str.strip() else "(No actions taken yet)"}

Now, provide your next Thought and Action, or your Final Answer.
"""
    return prompt
