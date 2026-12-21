"""Whether Piezario is up, and which build is running."""

from fastmcp import FastMCP

from piezario_mcp.client import BackendError, get_json


async def server_status() -> str:
    """Report whether Piezario is reachable and which version is deployed."""
    try:
        health = await get_json("/health")
        version = await get_json("/version")
    except BackendError as exc:
        return f"Piezario is down: {exc}"
    database = "ok" if health.get("database") == "ok" else "unreachable"
    return (
        f"Piezario {version['version']} ({version['git_sha']}) is up. "
        f"Database: {database}."
    )


def register(mcp: FastMCP) -> None:
    """Attach this module's tools."""
    mcp.tool(server_status)
