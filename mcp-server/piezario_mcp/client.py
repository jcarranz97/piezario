"""The one HTTP client. Forwards the caller's bearer token, never its own."""

from typing import Any

import httpx

from piezario_mcp.config import settings


class BackendError(Exception):
    """The backend answered with an error envelope, or not at all."""


async def get_json(path: str, token: str | None = None) -> Any:  # noqa: ANN401
    """GET ``path`` from the backend and return the decoded body."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx.AsyncClient(
        base_url=settings.piezario_api_url,
        timeout=settings.piezario_request_timeout,
    ) as client:
        try:
            response = await client.get(path, headers=headers)
        except httpx.HTTPError as exc:
            msg = "Piezario is not reachable right now."
            raise BackendError(msg) from exc
    if response.is_error:
        try:
            message = response.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = f"HTTP {response.status_code}"
        raise BackendError(message)
    return response.json()
