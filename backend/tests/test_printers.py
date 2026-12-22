"""Printers: finding, adding and watching them (FR-309 to FR-311)."""

import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.catalogs.models import CatalogMember
from app.config import settings
from app.models import utcnow
from app.printers import bridge, moonraker
from app.printers.models import Printer
from app.users.models import User
from tests.conftest import auth

ADDRESS = "192.168.7.20"


def _extruder(nozzle: float, temperature: float, target: float) -> dict[str, Any]:
    return {
        "nozzle_diameter": nozzle,
        "temperature": temperature,
        "target": target,
    }


class FakePrinter:
    """What a four-toolhead printer answers, and everything it was asked."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []
        self.key: str | None = None
        self.down = False
        self.objects: dict[str, Any] = {
            "webhooks": {"state": "ready", "state_message": "Printer is ready"},
            "print_stats": {
                "filename": "tag.gcode",
                "print_duration": 2956.0,
                "state": "printing",
                "message": "",
                "info": {"total_layer": 241, "current_layer": 157},
            },
            "virtual_sdcard": {"progress": 0.61},
            "display_status": {"progress": 0.7},
            "heater_bed": {"temperature": 65.0, "target": 65.0},
            "toolhead": {"extruder": "extruder"},
            "extruder": _extruder(0.4, 220.0, 220.0),
            "extruder1": _extruder(0.4, 31.0, 0.0),
            "extruder2": _extruder(0.2, 32.0, 0.0),
            "extruder3": _extruder(0.2, 32.0, 0.0),
            "print_task_config": {
                "filament_exist": [True, False, False, False],
                "filament_type": ["PLA", "NONE", "NONE", "NONE"],
                "filament_color_rgba": ["f55a7cFF", "FFFFFFFF", "FFFFFFFF", "FFFFFFFF"],
            },
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append((request.method, request.url.path))
        if self.down:
            raise httpx.ConnectTimeout("no answer")
        if self.key and request.headers.get("X-Api-Key") != self.key:
            return httpx.Response(401, json={"error": {"message": "Unauthorized"}})
        product = {
            "machine_type": "Snapmaker U1",
            "device_name": "Workshop",
            "serial_number": "TEST0001",
            "firmware_version": "1.5.2",
        }
        result: dict[str, Any] = {
            "/machine/system_info": {"system_info": {"product_info": product}},
            "/printer/info": {"hostname": "lava", "state": "ready"},
            "/printer/objects/query": {"status": self.objects},
            "/server/files/metadata": {"estimated_time": 4000},
        }[request.url.path]
        return httpx.Response(200, json={"result": result})


@pytest.fixture
def printer(monkeypatch) -> FakePrinter:
    fake = FakePrinter()

    def connect(address, port=7125, api_key=None, timeout=4.0):
        del port, timeout
        return httpx.Client(
            base_url=f"http://{address}",
            headers={"X-Api-Key": api_key} if api_key else {},
            transport=httpx.MockTransport(fake),
        )

    monkeypatch.setattr(moonraker, "connect", connect)
    return fake


def _round(db, identified=None) -> None:
    """What the bridge does every couple of seconds."""
    estimates = bridge.Estimates()
    for target in bridge.targets(db, identified or {}):
        bridge.record(db, bridge.ask(target, estimates))
    db.commit()


def _owner(db, catalog) -> User:
    return db.scalar(
        select(User)
        .join(CatalogMember, CatalogMember.user_id == User.id)
        .where(CatalogMember.catalog_id == catalog.id)
    )


def test_an_added_printer_tells_how_it_is(client, db, make_user, gh_catalog, printer):
    headers = auth(_owner(db, gh_catalog))
    url = f"/api/v1/catalogs/{gh_catalog.id}/printers"
    added = client.post(url, headers=headers, json={"address": ADDRESS})
    assert added.status_code == 201, added.text
    assert added.json()["state"] == "connecting"
    again = client.post(url, headers=headers, json={"address": ADDRESS})
    assert (again.status_code, again.json()["error"]["code"]) == (409, "PRINTER_EXISTS")

    _round(db)
    (p,) = client.get(url, headers=headers).json()
    assert (p["name"], p["model"], p["serial"]) == (
        "Workshop",
        "Snapmaker U1",
        "TEST0001",
    )
    assert p["nozzles"] == [0.4, 0.4, 0.2, 0.2]  # not the same in every toolhead
    assert p["state"] == "printing"
    s = p["status"]
    assert (s["job"], s["progress"], s["remaining"]) == ("tag.gcode", 0.7, 1200)
    assert (s["layer"], s["layers"]) == (157, 241)
    first, second, *_rest = s["toolheads"]
    assert first["filament"] == {"type": "PLA", "color": "#F55A7C"}
    assert first["active"]
    assert second["filament"] is None
    # Watching a printer must never be able to touch it.
    assert {method for method, _path in printer.asked} == {"GET"}

    assert client.get(url, headers=auth(make_user("eve"))).status_code == 404


def test_a_silent_printer_is_offline(client, db, gh_catalog, printer):
    headers = auth(_owner(db, gh_catalog))
    url = f"/api/v1/catalogs/{gh_catalog.id}/printers"
    client.post(url, headers=headers, json={"address": ADDRESS, "name": "Mine"})
    _round(db)
    printer.down = True
    _round(db)
    (p,) = client.get(url, headers=headers).json()
    assert p["state"] == "printing"  # for half a minute it may just be slow
    row = db.scalar(select(Printer))
    row.status_at = utcnow() - dt.timedelta(seconds=31)
    db.commit()
    (p,) = client.get(url, headers=headers).json()
    assert (p["state"], p["name"]) == ("offline", "Mine")
    assert p["status"]["job"] == "tag.gcode"  # what it was doing
    assert "does not answer" in p["contact_error"]

    printer.down = False
    printer.objects["webhooks"] = {"state": "shutdown", "state_message": "MCU lost"}
    _round(db)
    (p,) = client.get(url, headers=headers).json()
    assert (p["state"], p["status"]["error"]) == ("error", "MCU lost")
    assert p["contact_error"] is None


def test_a_key_is_used_and_never_shown(client, db, gh_catalog, printer):
    printer.key = "s3cret-key"
    headers = auth(_owner(db, gh_catalog))
    url = f"/api/v1/catalogs/{gh_catalog.id}/printers"
    p = client.post(url, headers=headers, json={"address": ADDRESS}).json()
    _round(db)
    (seen,) = client.get(url, headers=headers).json()
    assert "API key" in seen["contact_error"]
    changed = client.patch(
        f"/api/v1/printers/{p['id']}", headers=headers, json={"api_key": "s3cret-key"}
    )
    assert changed.json()["has_api_key"]
    assert "s3cret" not in changed.text
    row = db.scalar(select(Printer))
    assert b"s3cret" not in row.credentials
    _round(db)
    (seen,) = client.get(url, headers=headers).json()
    assert seen["state"] == "printing"

    assert (
        client.delete(f"/api/v1/printers/{p['id']}", headers=headers).status_code == 204
    )
    assert client.get(url, headers=headers).json() == []
    db.refresh(row)
    assert row.credentials is None
    assert bridge.targets(db, {}) == []  # and it is left alone


@pytest.mark.parametrize("address", ["8.8.8.8", "127.0.0.1", "169.254.169.254", "u1"])
def test_only_the_local_network_is_reached(client, db, gh_catalog, address):
    r = client.post(
        f"/api/v1/catalogs/{gh_catalog.id}/printers",
        headers=auth(_owner(db, gh_catalog)),
        json={"address": address},
    )
    assert r.status_code == 422


def test_a_scan_finds_printers(  # noqa: PLR0913, PLR0917
    client, db, make_user, gh_catalog, printer, monkeypatch
):
    del printer
    headers = auth(_owner(db, gh_catalog))
    url = f"/api/v1/catalogs/{gh_catalog.id}/printer-scans"
    monkeypatch.setattr(settings, "PRINTER_SUBNETS", ["192.168.7.0/27"])
    monkeypatch.setattr(bridge, "_open", lambda address: address == ADDRESS)
    scan = client.post(url, headers=headers).json()
    assert scan["status"] == "queued"
    assert client.post(url, headers=headers).json()["id"] == scan["id"]
    with ThreadPoolExecutor(2) as pool:
        assert bridge.run_scan(db, pool)
        assert not bridge.run_scan(db, pool)
    mine = f"/api/v1/printer-scans/{scan['id']}"
    done = client.get(mine, headers=headers).json()
    assert done["status"] == "done"
    (found,) = done["found"]
    assert (found["address"], found["model"]) == (ADDRESS, "Snapmaker U1")
    assert not found["added"]
    client.post(
        f"/api/v1/catalogs/{gh_catalog.id}/printers",
        headers=headers,
        json={"address": ADDRESS},
    )
    assert client.get(mine, headers=headers).json()["found"][0]["added"]
    assert client.get(mine, headers=auth(make_user("eve"))).status_code == 404

    monkeypatch.setattr(settings, "PRINTER_SUBNETS", [])
    blind = client.post(url, headers=headers).json()
    with ThreadPoolExecutor(2) as pool:
        bridge.run_scan(db, pool)
    told = client.get(f"/api/v1/printer-scans/{blind['id']}", headers=headers).json()
    assert told["status"] == "failed"
    assert "by its address" in told["error"]
