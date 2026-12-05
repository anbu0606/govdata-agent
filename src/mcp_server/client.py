"""MCP clients for GovData-Agent.

Two ways to reach the same six tools:

- LocalMCPClient: calls the MCPServer object inside this Python process.
  Fast, used by default and in most tests.
- StdioMCPClient: starts `python -m src.mcp_server.server` as a subprocess and
  speaks real MCP (JSON-RPC 2.0 over stdin/stdout) using the official SDK
  client. This is exactly how Claude Desktop, Cursor or VS Code would connect.

Both expose `call_tool(name, arguments)` and `list_tools()`, so the agent does not
care which transport is used (set MCP_TRANSPORT=stdio to switch).
"""

import json
import sys
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Dict, List, Optional

from src.config import PROJECT_ROOT, settings
from src.mcp_server.server import mcp_server


def _parse_tool_result(name: str, raw_result: Any) -> Any:
    """Turn an MCP CallToolResult into a Python object (dict, list or str)."""
    if getattr(raw_result, "is_error", False) or getattr(raw_result, "isError", False):
        content = getattr(raw_result, "content", None) or []
        error_msg = getattr(content[0], "text", "Unknown MCP Error") if content else "Unknown MCP Error"
        raise RuntimeError(f"MCP Tool '{name}' failed: {error_msg}")

    content = getattr(raw_result, "content", None)
    if not content:
        structured = getattr(raw_result, "structured_content", None) or getattr(raw_result, "structuredContent", None)
        return structured
    text_data = getattr(content[0], "text", "")
    try:
        return json.loads(text_data)
    except (json.JSONDecodeError, TypeError):
        return text_data


class LocalMCPClient:
    """Invoke MCP tools in-process (no subprocess, no JSON-RPC framing)."""

    transport = "inprocess"

    def __init__(self, server=mcp_server):
        self.server = server

    async def list_tools(self) -> List[Dict[str, Any]]:
        tools = await self.server.list_tools()
        return [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": getattr(t, "input_schema", None) or getattr(t, "inputSchema", {}),
            }
            for t in tools
        ]

    async def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Any:
        raw_result = await self.server.call_tool(name, arguments or {})
        return _parse_tool_result(name, raw_result)


class StdioMCPClient:
    """Real MCP client: subprocess server + JSON-RPC over stdio.

    Use as an async context manager so the subprocess is always cleaned up:

        async with StdioMCPClient() as mcp:
            tools = await mcp.list_tools()
            result = await mcp.call_tool("execute_query", {"sql_query": "SELECT 1"})
    """

    transport = "stdio"

    def __init__(self, command: Optional[str] = None, args: Optional[List[str]] = None):
        from mcp import StdioServerParameters

        self.params = StdioServerParameters(
            command=command or sys.executable,
            args=args or ["-m", "src.mcp_server.server"],
            cwd=str(PROJECT_ROOT),
        )
        self._client = None

    async def __aenter__(self) -> "StdioMCPClient":
        from mcp import Client

        self._client = Client(self.params)
        await self._client.__aenter__()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._client is not None:
            await self._client.__aexit__(exc_type, exc, tb)
            self._client = None

    def _require(self):
        if self._client is None:
            raise RuntimeError("StdioMCPClient is not connected; use 'async with StdioMCPClient() as mcp:'")
        return self._client

    async def list_tools(self) -> List[Dict[str, Any]]:
        result = await self._require().list_tools()
        return [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": getattr(t, "input_schema", None) or getattr(t, "inputSchema", {}),
            }
            for t in result.tools
        ]

    async def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Any:
        raw_result = await self._require().call_tool(name, arguments or {})
        return _parse_tool_result(name, raw_result)


@asynccontextmanager
async def open_mcp_client(transport: Optional[str] = None) -> AsyncIterator[Any]:
    """Yield an MCP client for the configured transport ('inprocess' or 'stdio')."""
    transport = (transport or settings.mcp_transport or "inprocess").lower()
    if transport == "stdio":
        async with StdioMCPClient() as client:
            yield client
    else:
        yield local_mcp_client


local_mcp_client = LocalMCPClient()
