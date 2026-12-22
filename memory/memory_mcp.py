#!/Users/amanpareek/Desktop/local-agent/.venv/bin/python
"""
Lightweight FastMCP Server exposing SQLite FTS5 Persistent Memory to Claude Code.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from mcp.server.mcpserver import MCPServer as _MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as _MCPServer
from memory_store import delete_memory, list_memories, save_memory, search_memories, seed_defaults

mcp = _MCPServer("local-memory")
seed_defaults()


@mcp.tool()
def memory_save(key: str, content: str, kind: str = "lesson", tags: str = "") -> str:
    """Save or update a persistent memory (kind: skill, preference, lesson, qa, ats_quirk, video_preset, fact)."""
    res = save_memory(key=key, content=content, kind=kind, tags=tags, source="mcp")
    return json.dumps({"saved": True, "key": res["key"], "kind": res["kind"]}, indent=2)


@mcp.tool()
def memory_search(query: str, kind: str = "", limit: int = 6) -> str:
    """Search persistent SQLite FTS5 memory for skills, preferences, ATS quirks, Q&A answers, or past lessons."""
    rows = search_memories(query=query, kind=kind or None, limit=limit)
    compact = [{"key": r["key"], "kind": r["kind"], "tags": r["tags"], "content": r["content"]} for r in rows]
    return json.dumps(compact, indent=2)


@mcp.tool()
def memory_list(kind: str = "", limit: int = 20) -> str:
    """List saved memories, optionally filtered by kind."""
    rows = list_memories(kind=kind or None, limit=limit)
    compact = [{"key": r["key"], "kind": r["kind"], "tags": r["tags"], "content": r["content"]} for r in rows]
    return json.dumps(compact, indent=2)


@mcp.tool()
def memory_delete(key: str) -> str:
    """Delete a memory by exact key."""
    return json.dumps({"deleted": delete_memory(key)})


if __name__ == "__main__":
    mcp.run()
