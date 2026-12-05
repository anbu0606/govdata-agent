"""GovData-Agent Model Context Protocol (MCP) Server.

Exposes standardized, secure JSON-RPC 2.0 database tools to LLMs and agent frameworks.
Integrated with deterministic AST Guardrails (sqlglot).
Compatible with MCP SDK 2.x (MCPServer).
"""

import sys
import json
from typing import Any, Dict, List, Optional
from mcp.server.mcpserver import MCPServer
from src.database.connection import db_manager
from src.database.schema_catalog import catalog
from src.guardrails.sql_guard import SQLGuardrail
from src.guardrails.exceptions import SQLGuardrailError
from src.config import settings

# Initialize MCP Server
mcp_server = MCPServer(settings.mcp_server_name)

# FastMCP alias for backward compatibility and cross-framework imports
FastMCP = MCPServer


def _guardrail_message(exc: Exception) -> str:
    """Error text fed back to the LLM; always starts with 'Guardrail Violation:'."""
    msg = str(exc)
    return msg if msg.startswith("Guardrail Violation") else f"Guardrail Violation: {msg}"

@mcp_server.tool(
    name="get_database_schema",
    description=(
        "Returns the complete schema of all accessible municipal database tables, "
        "including column names, SQLite data types, primary keys, foreign key joins, "
        "and business domain annotations."
    )
)
def get_database_schema() -> Dict[str, Any]:
    """Retrieve full database catalog and structural relationships."""
    try:
        return catalog.get_full_schema()
    except Exception as exc:
        return {"error": f"Failed to retrieve database schema: {str(exc)}"}

@mcp_server.tool(
    name="get_database_schema_markdown",
    description=(
        "Returns an LLM-optimized Markdown representation of the complete municipal "
        "database schema, detailing column semantics, primary/foreign keys, and join paths."
    )
)
def get_database_schema_markdown() -> str:
    """Retrieve Markdown formatted schema context."""
    try:
        return catalog.format_schema_markdown()
    except Exception as exc:
        return f"Error retrieving schema markdown: {str(exc)}"

@mcp_server.tool(
    name="describe_table",
    description=(
        "Returns detailed column specifications, foreign keys, distinct categorical values, "
        "and 3 sample records for a specific table to guide accurate query filtering."
    )
)
def describe_table(table_name: str) -> Dict[str, Any]:
    """Describe a specific table with schema, samples, and categorical values.
    
    Args:
        table_name: Name of table (e.g. 'departments', 'budget_allocations', 
                    'service_incidents', 'contractor_work_orders')
    """
    try:
        return catalog.describe_table(table_name=table_name)
    except Exception as exc:
        return {
            "error": str(exc),
            "table_name": table_name,
            "available_tables": catalog.get_table_names()
        }

@mcp_server.tool(
    name="get_table_sample",
    description=(
        "Fetches a preview sample of rows from a specified table. Useful for inspecting "
        "data values and formats before composing complex joins."
    )
)
def get_table_sample(table_name: str, limit: int = 5) -> Dict[str, Any]:
    """Fetch sample records from a table.
    
    Args:
        table_name: Name of the table to sample
        limit: Number of sample records (1 to 20, default 5)
    """
    try:
        safe_limit = min(max(1, limit), 20)
        allowed_tables = catalog.get_table_names()
        if table_name not in allowed_tables:
            return {
                "error": f"Table '{table_name}' does not exist.",
                "available_tables": allowed_tables,
                "rows": []
            }
        # Even internal SQL goes through the guardrail: one path to the database.
        sanitized = SQLGuardrail.validate_and_sanitize(
            f"SELECT * FROM {table_name} LIMIT {safe_limit}",
            default_limit=safe_limit,
            max_limit=20,
        )
        return db_manager.execute_read_only_query(sanitized, max_rows=safe_limit)
    except SQLGuardrailError as exc:
        return {"error": _guardrail_message(exc), "table_name": table_name, "rows": []}
    except Exception as exc:
        return {"error": str(exc), "table_name": table_name, "rows": []}

@mcp_server.tool(
    name="execute_query",
    description=(
        "Executes a validated read-only SQL SELECT query against the municipal database. "
        "Enforces deterministic AST guardrail validation (blocking mutations, allowlist checks, "
        "and auto-LIMIT injection), defense-in-depth read-only protection, and execution timing."
    )
)
def execute_query(sql_query: str, max_rows: int = 100) -> Dict[str, Any]:
    """Execute a read-only SQL query through deterministic AST guardrails.
    
    Args:
        sql_query: Read-only SQL SELECT query to execute.
        max_rows: Maximum records to return (defaults to 100, hard capped at 500).
    """
    safe_max_rows = min(max(1, max_rows), settings.max_sql_limit)
    try:
        # Step 1: Deterministic AST Guardrail pass
        sanitized_sql = SQLGuardrail.validate_and_sanitize(
            raw_sql=sql_query,
            default_limit=safe_max_rows,
            max_limit=settings.max_sql_limit
        )

        # Step 2: Execute sanitized query on read-only connection
        res = db_manager.execute_read_only_query(
            query=sanitized_sql,
            max_rows=safe_max_rows
        )
        res["sanitized_sql"] = sanitized_sql
        return res
    except SQLGuardrailError as exc:
        return {
            "error": _guardrail_message(exc),
            "guardrail_blocked": True,
            "violation_type": type(exc).__name__,
            "sql_query": sql_query,
            "columns": [],
            "rows": [],
            "row_count": 0,
            "truncated": False,
            "execution_time_ms": 0.0
        }
    except Exception as exc:
        return {
            "error": str(exc),
            "guardrail_blocked": False,
            "sql_query": sql_query,
            "columns": [],
            "rows": [],
            "row_count": 0,
            "truncated": False,
            "execution_time_ms": 0.0
        }

@mcp_server.tool(
    name="get_telemetry_summary",
    description=(
        "Returns high-level analytical KPI telemetry across the municipal operations database, "
        "such as total budget allocated, total actual expenditure, active incidents, "
        "and contractor work orders count."
    )
)
def get_telemetry_summary() -> Dict[str, Any]:
    """Retrieve operational telemetry and aggregate health indicators."""
    summary_query = """
    SELECT 
        (SELECT COUNT(*) FROM departments) as total_departments,
        (SELECT ROUND(SUM(budget_allocated), 2) FROM budget_allocations) as total_budget_allocated,
        (SELECT ROUND(SUM(actual_spent), 2) FROM budget_allocations) as total_actual_spent,
        (SELECT COUNT(*) FROM service_incidents) as total_incidents,
        (SELECT COUNT(*) FROM service_incidents WHERE status IN ('Open', 'In Progress', 'Escalated')) as active_incidents,
        (SELECT COUNT(*) FROM contractor_work_orders) as total_work_orders,
        (SELECT ROUND(SUM(total_cost), 2) FROM contractor_work_orders) as total_contractor_spend;
    """
    try:
        res = db_manager.execute_read_only_query(summary_query)
        return res["rows"][0] if res["rows"] else {}
    except Exception as exc:
        return {"error": f"Failed to retrieve telemetry summary: {str(exc)}"}

def run_stdio() -> None:
    """Run the MCP server over stdio (how Claude Desktop, IDEs and StdioMCPClient connect).

    stdout is reserved for JSON-RPC messages, so logs must go to stderr.
    """
    import asyncio
    print(f"Starting {settings.mcp_server_name} on stdio transport...", file=sys.stderr)
    asyncio.run(mcp_server.run_stdio_async())

if __name__ == "__main__":
    run_stdio()
