"""Unified MCP Client interface for GovData-Agent.

Enables both direct in-memory invocation and standard JSON-RPC 2.0 tool execution.
"""

import json
from typing import Any, Dict, List, Optional
from src.mcp_server.server import mcp_server

class LocalMCPClient:
    """Client for invoking MCP tools locally within the Python process."""

    def __init__(self, server=mcp_server):
        self.server = server

    async def list_tools(self) -> List[Dict[str, Any]]:
        """List registered MCP tools with schema and descriptions."""
        tools = await self.server.list_tools()
        return [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.input_schema if hasattr(t, "input_schema") else {}
            }
            for t in tools
        ]

    async def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Any:
        """Call an MCP tool by name with arguments and parse JSON content.
        
        Args:
            name: Tool name
            arguments: Dictionary of arguments
            
        Returns:
            Parsed JSON object or raw text string
        """
        args = arguments or {}
        raw_result = await self.server.call_tool(name, args)
        
        # Check if error flagged
        if getattr(raw_result, "is_error", False):
            error_msg = raw_result.content[0].text if raw_result.content else "Unknown MCP Error"
            raise RuntimeError(f"MCP Tool '{name}' failed: {error_msg}")

        if not raw_result.content:
            return None

        first_content = raw_result.content[0]
        text_data = getattr(first_content, "text", "")

        try:
            return json.loads(text_data)
        except (json.JSONDecodeError, TypeError):
            return text_data

local_mcp_client = LocalMCPClient()
