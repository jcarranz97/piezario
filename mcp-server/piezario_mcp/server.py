"""Entry point: build the FastMCP server and serve it over HTTP."""

import logging

from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

from piezario_mcp.config import settings
from piezario_mcp.tools import register_all

logger = logging.getLogger("piezario_mcp")

mcp: FastMCP = FastMCP(
    name="Piezario",
    instructions=(
        "Tools for Piezario, a catalog of printable projects: look up "
        "projects, their cost and printable files, record filament and "
        "supply purchases, and run a project's customizer. Authenticate "
        "with a Piezario personal API token sent as 'Authorization: Bearer'."
    ),
)
register_all(mcp)


@mcp.custom_route("/health", methods=["GET"])
async def health(_request: Request) -> JSONResponse:
    """Liveness probe. Does not call the backend."""
    return JSONResponse({"status": "ok", "service": "piezario-mcp"})


def main() -> None:
    """Serve over streamable HTTP."""
    logging.basicConfig(level=logging.INFO)
    logger.info(
        "Piezario MCP on %s:%s%s → %s",
        settings.mcp_host,
        settings.mcp_port,
        settings.mcp_path,
        settings.piezario_api_url,
    )
    mcp.run(
        transport="http",
        host=settings.mcp_host,
        port=settings.mcp_port,
        path=settings.mcp_path,
    )


if __name__ == "__main__":
    main()
