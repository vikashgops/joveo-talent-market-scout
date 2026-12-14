"""MCP server: the job search as a tool another agent can call.

    pip install -r requirements-mcp.txt
    python scripts/mcp_server.py

Speaks MCP over stdio, so an MCP client (Claude Desktop, an IDE, another agent) can
call `search_jobs` and get the same postings the graph's own tool returns. It is a
second front door to `app/mcp_tools.search_jobs`, not a second implementation.

Nothing here needs a model key: with no jobs keys the search reads the recorded
fixture dataset and says so in `notes`.

The SDK renamed its high-level server class in v2 (`FastMCP` became `MCPServer`), so
this tries v2 first and falls back to v1 rather than pinning one.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _server_class():
    try:                                    # MCP SDK 2.x
        from mcp.server.mcpserver import MCPServer

        return MCPServer
    except ImportError:
        pass
    try:                                    # MCP SDK 1.x
        from mcp.server.fastmcp import FastMCP

        return FastMCP
    except ImportError:
        return None


def main() -> int:
    server_class = _server_class()
    if server_class is None:
        print("this server needs the MCP SDK: pip install -r requirements-mcp.txt", file=sys.stderr)
        return 2

    from app.mcp_tools import search_jobs

    server = server_class("talent-market-scout")

    @server.tool()
    def search_jobs_tool(titles: list[str], location: str = "", country: str = "in",
                         days: int = 30, limit: int = 50) -> dict:
        """Search live job postings for one or more job titles in one location.

        Args:
            titles: Job titles to search for, as they appear in postings.
            location: City, region or country to search in. Empty means the whole country.
            country: Two-letter country code (in, us, gb, au, ca, de, fr, nl, sg).
            days: How many days back to search.
            limit: Maximum postings to return.
        """
        return search_jobs(titles=titles, location=location, country=country,
                           days=days, limit=limit)

    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
