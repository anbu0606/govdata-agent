"""Talk to the GovAgent MCP server the way any MCP host would: over stdio.

Usage (inside govdata-agent):  python scripts/mcp_demo.py
It starts the server as a subprocess, lists its tools, runs one safe query and one attack.
"""

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.mcp_server.client import StdioMCPClient  # noqa: E402


async def main() -> None:
    async with StdioMCPClient() as mcp:
        tools = await mcp.list_tools()
        print("Tools the server advertises:")
        for t in tools:
            print(f"  - {t['name']}: {t['description'][:70]}...")

        print("\nSafe query:")
        ok = await mcp.call_tool("execute_query", {"sql_query": "SELECT division, COUNT(*) AS n FROM departments GROUP BY division"})
        print(json.dumps(ok, indent=2))

        print("\nAttack (blocked by the guardrail inside the server):")
        bad = await mcp.call_tool("execute_query", {"sql_query": "SELECT * FROM departments; DROP TABLE departments"})
        print(bad["error"])


if __name__ == "__main__":
    asyncio.run(main())
