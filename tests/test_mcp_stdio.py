"""Real MCP over stdio: spawn the server as a subprocess and talk JSON-RPC to it."""

import pytest
from src.mcp_server.client import StdioMCPClient


@pytest.mark.asyncio
async def test_stdio_server_lists_tools_and_runs_guarded_query():
    async with StdioMCPClient() as mcp:
        names = {t["name"] for t in await mcp.list_tools()}
        assert {"execute_query", "describe_table", "get_database_schema"} <= names

        ok = await mcp.call_tool("execute_query", {"sql_query": "SELECT COUNT(*) AS n FROM departments"})
        assert ok["rows"] == [{"n": 6}]
        assert ok["sanitized_sql"].endswith("LIMIT 100")

        blocked = await mcp.call_tool("execute_query", {"sql_query": "DROP TABLE departments"})
        assert blocked["guardrail_blocked"] is True
        assert blocked["violation_type"] == "DisallowedStatementError"
