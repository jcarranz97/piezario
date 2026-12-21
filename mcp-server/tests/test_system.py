import httpx
import pytest
import respx

from piezario_mcp.config import settings
from piezario_mcp.tools.system import server_status

API = settings.piezario_api_url


@respx.mock
async def test_server_status_up():
    respx.get(f"{API}/health").mock(
        return_value=httpx.Response(200, json={"status": "ok", "database": "ok"})
    )
    respx.get(f"{API}/version").mock(
        return_value=httpx.Response(
            200, json={"name": "Piezario API", "version": "0.1.0", "git_sha": "abc"}
        )
    )
    assert await server_status() == "Piezario 0.1.0 (abc) is up. Database: ok."


@respx.mock
async def test_server_status_down():
    respx.get(f"{API}/health").mock(side_effect=httpx.ConnectError("refused"))
    assert (await server_status()).startswith("Piezario is down")


@pytest.mark.parametrize("status", [500, 503])
@respx.mock
async def test_server_status_error_envelope(status):
    respx.get(f"{API}/health").mock(
        return_value=httpx.Response(
            status, json={"success": False, "error": {"message": "boom"}}
        )
    )
    assert await server_status() == "Piezario is down: boom"
