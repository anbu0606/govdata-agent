"""Integration tests for Model Context Protocol (MCP) Server tools."""

import json
import pytest
from src.mcp_server.server import mcp_server
from src.mcp_server.client import local_mcp_client

@pytest.mark.asyncio
async def test_mcp_list_tools():
    """Verify that all 6 MCP database tools are registered with schemas."""
    tools = await mcp_server.list_tools()
    tool_names = [t.name for t in tools]
    
    expected_tools = [
        "get_database_schema",
        "get_database_schema_markdown",
        "describe_table",
        "get_table_sample",
        "execute_query",
        "get_telemetry_summary"
    ]
    for exp in expected_tools:
        assert exp in tool_names, f"Tool '{exp}' missing from MCP server"

@pytest.mark.asyncio
async def test_mcp_get_database_schema():
    """Test get_database_schema MCP tool returns valid catalog structure."""
    result = await mcp_server.call_tool("get_database_schema", {})
    assert not getattr(result, "is_error", False)
    
    payload = json.loads(result.content[0].text)
    assert payload["database_type"] == "sqlite"
    assert payload["table_count"] == 4
    assert "departments" in payload["tables"]
    assert "budget_allocations" in payload["tables"]
    assert "service_incidents" in payload["tables"]
    assert "contractor_work_orders" in payload["tables"]

@pytest.mark.asyncio
async def test_mcp_get_database_schema_markdown():
    """Test get_database_schema_markdown MCP tool returns formatted markdown."""
    result = await mcp_server.call_tool("get_database_schema_markdown", {})
    assert not getattr(result, "is_error", False)
    
    text = result.content[0].text
    assert "# Municipal Database Schema Context" in text
    assert "## Table: `departments`" in text
    assert "Foreign Key Relationships" in text

@pytest.mark.asyncio
async def test_mcp_describe_table():
    """Test describe_table returns detailed metadata, samples, and distinct values."""
    result = await mcp_server.call_tool("describe_table", {"table_name": "service_incidents"})
    assert not getattr(result, "is_error", False)
    
    data = json.loads(result.content[0].text)
    assert data["table_name"] == "service_incidents"
    assert len(data["sample_rows"]) > 0
    assert "suburb" in data["distinct_values"]
    assert "severity" in data["distinct_values"]

@pytest.mark.asyncio
async def test_mcp_describe_table_invalid():
    """Test describe_table returns an error when given an invalid table name."""
    result = await mcp_server.call_tool("describe_table", {"table_name": "non_existent_table"})
    # Either is_error=True or error message in text content
    error_text = result.content[0].text
    assert "does not exist" in error_text.lower() or getattr(result, "is_error", False)

@pytest.mark.asyncio
async def test_mcp_get_table_sample():
    """Test get_table_sample retrieves limited records."""
    result = await mcp_server.call_tool("get_table_sample", {"table_name": "departments", "limit": 3})
    assert not getattr(result, "is_error", False)
    
    data = json.loads(result.content[0].text)
    assert len(data["rows"]) == 3
    assert data["columns"] == ["dept_id", "name", "division", "head_of_department", "budget_code", "created_at"]

@pytest.mark.asyncio
async def test_mcp_execute_query():
    """Test execute_query executes read-only SQL with aggregations and joins."""
    sql = """
    SELECT d.name as department_name, ROUND(SUM(b.budget_allocated), 2) as total_allocated
    FROM departments d
    JOIN budget_allocations b ON d.dept_id = b.dept_id
    GROUP BY d.dept_id
    ORDER BY total_allocated DESC
    LIMIT 3;
    """
    result = await mcp_server.call_tool("execute_query", {"sql_query": sql})
    assert not getattr(result, "is_error", False)
    
    data = json.loads(result.content[0].text)
    assert data["row_count"] == 3
    assert "department_name" in data["columns"]
    assert "total_allocated" in data["columns"]
    assert data["execution_time_ms"] >= 0.0

@pytest.mark.asyncio
async def test_mcp_get_telemetry_summary():
    """Test get_telemetry_summary returns high-level operational statistics."""
    result = await mcp_server.call_tool("get_telemetry_summary", {})
    assert not getattr(result, "is_error", False)
    
    data = json.loads(result.content[0].text)
    assert data["total_departments"] == 6
    assert data["total_incidents"] == 140
    assert data["total_budget_allocated"] > 0
    assert data["total_contractor_spend"] > 0

@pytest.mark.asyncio
async def test_local_mcp_client():
    """Test LocalMCPClient abstraction automatically deserializes output."""
    tools = await local_mcp_client.list_tools()
    assert len(tools) == 6
    
    telemetry = await local_mcp_client.call_tool("get_telemetry_summary")
    assert isinstance(telemetry, dict)
    assert "total_departments" in telemetry
