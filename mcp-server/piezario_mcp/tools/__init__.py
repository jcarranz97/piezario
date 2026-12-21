"""Tool registration. One module per area; Phase 5 adds the real ones."""

from fastmcp import FastMCP

from piezario_mcp.tools import system


def register_all(mcp: FastMCP) -> None:
    """Attach every tool module to the server."""
    system.register(mcp)
