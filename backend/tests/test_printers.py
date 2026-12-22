"""Printers: finding, adding and watching them (FR-309 to FR-311)."""

import base64
import datetime as dt
import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from websockets.sync.server import serve

from app import storage
from app.audit_log.models import ActionChannel, AuditLog
from app.catalogs.models import CatalogMember
from app.config import settings
from app.imports.kinds import FileKind
from app.jobs.models import JobStatus
from app.models import utcnow
from app.printers import bambu, bridge, camera, moonraker, printing
from app.printers.common import PrinterError
from app.printers.models import Printer, PrinterFrame, PrintJob, PrintStatus
from app.projects.models import FileOrigin, Project, ProjectFile
from app.slicing.models import (
    SliceJob,
    SliceJobFile,
    SlicePrint,
    SlicerStatus,
    SlicerVersion,
)
from app.users.models import User
from tests.conftest import auth

ADDRESS = "192.168.7.20"
PNG = b"\x89PNG\r\n\x1a\n"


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
        self.uploaded: list[bytes] = []
        self.script = ""
        self.refuse: dict[str, str] = {}
        self.jobs: list[dict[str, Any]] = []
        self.image = b""
        self.thumbnails: list[dict[str, Any]] = []
        self.taken: dict[str, str] = {}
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

    def told(self) -> list[str]:
        """What it was told to do, in order."""
        return [path for method, path in self.asked if method == "POST"]

    def end(self, how: str) -> None:
        state = {"completed": "complete", "cancelled": "cancelled"}.get(how, "error")
        self.objects["print_stats"]["state"] = state
        self.jobs[0] |= {"status": how, "total_duration": 171.6}

    def _do(self, request: httpx.Request) -> httpx.Response:
        path, stats = request.url.path, self.objects["print_stats"]
        if path in self.refuse:
            return httpx.Response(400, json={"error": {"message": self.refuse[path]}})
        if path == "/server/files/upload":
            self.uploaded.append(request.content)
        elif path == "/printer/gcode/script":
            self.script = json.loads(request.content)["script"]
            name = self.script.split('FILENAME="')[1].split('"')[0]
            stats |= {"state": "printing", "filename": name}
            self.jobs.insert(0, {"filename": name, "status": "in_progress"})
        elif path == "/printer/print/pause":
            stats["state"] = "paused"
        elif path == "/printer/print/resume":
            stats["state"] = "printing"
        elif path == "/printer/print/cancel":
            self.end("cancelled")
        return httpx.Response(200, json={"result": "ok"})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append((request.method, request.url.path))
        if self.down:
            raise httpx.ConnectTimeout("no answer")
        if self.key and request.headers.get("X-Api-Key") != self.key:
            return httpx.Response(401, json={"error": {"message": "Unauthorized"}})
        if request.method == "POST":
            return self._do(request)
        if request.url.path.startswith("/server/files/gcodes/"):
            return httpx.Response(200, content=PNG + request.url.path.encode())
        if request.url.path == "/server/files/camera/monitor.jpg":
            return httpx.Response(200, content=self.image, headers=self.taken)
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
            "/server/files/metadata": {
                "estimated_time": 4000,
                "nozzle_diameter_list": [0.4],
                "filament_type": "PLA;",
                "filament_weight": [0.43],
                "slicer": 'odd"; M104 S999',
                "thumbnails": self.thumbnails,
            },
            "/server/history/list": {"jobs": self.jobs},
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
        answer = bridge.ask(target, estimates, bambu.Links())
        bridge.record(db, answer)
        db.commit()
        bridge.tend(db, answer, bambu.Links())
    db.expire_all()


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
    monkeypatch.setattr(bridge, "_open", lambda *at: at == (ADDRESS, 7125))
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


# --- printing -----------------------------------------------------------------

GCODE = """; HEADER
G1 X1 Y1 E1
; first_layer_bed_temperature = {bed}
; nozzle_diameter = {nozzle},{nozzle},{nozzle},{nozzle}
; printer_model = {model}
"""


@pytest.fixture
def workshop(client, db, gh_catalog, printer):
    """A free printer in the catalog, seen once."""
    printer.objects["print_stats"]["state"] = "standby"
    printer.objects["extruder1"]["nozzle_diameter"] = 0.4
    loaded = printer.objects["print_task_config"]
    loaded["filament_exist"] = [True, True, True, False]
    loaded["filament_type"] = ["PLA", "ABS", "PLA", "NONE"]
    loaded["filament_color_rgba"] = ["F55A7CFF", "8C9099FF", "111111FF", "FFFFFFFF"]
    p = client.post(
        f"/api/v1/catalogs/{gh_catalog.id}/printers",
        headers=auth(_owner(db, gh_catalog)),
        json={"address": ADDRESS},
    ).json()
    _round(db)
    return p


@pytest.fixture
def sliced(db, gh_catalog):
    """Makes finished slices, as the slicer would leave them."""
    version = SlicerVersion(
        family="snapmaker-orca", version="1", status=SlicerStatus.ACTIVE
    )
    db.add(version)
    db.flush()

    def make(*filaments, bed=65, nozzle=0.4, model="Snapmaker U1") -> SliceJob:
        text = GCODE.format(bed=bed, nozzle=nozzle, model=model)
        sha, key = storage.save_bytes(text.encode(), gh_catalog.id)
        plate = {
            "plate": 1,
            "names": ["Link"],
            "seconds": 155,
            "grams": 0.43,
            "filaments": [
                {"slot": n, "type": kind, "color": color, "grams": 0.4, "metres": 0.1}
                for n, (kind, color) in enumerate(filaments, 1)
            ],
        }
        job = SliceJob(
            catalog_id=gh_catalog.id,
            input_name="Eslabón pequeño.3mf",
            family=version.family,
            slicer_version_id=version.id,
            presets={"process": {"ref": "x", "name": "0.20mm"}},
            channel=ActionChannel.WEB,
            cache_key=uuid.uuid4().hex,
            status=JobStatus.DONE,
            summary={"sliced": True, "plates": 1, "per_plate": [plate]},
        )
        db.add(job)
        db.flush()
        db.add(
            SliceJobFile(
                job_id=job.id,
                rel_path="plate_1.gcode",
                size_bytes=len(text),
                content_hash=sha,
                storage_key=key,
            )
        )
        db.commit()
        return job

    return make


def _queue(client, headers, catalog) -> dict[str, Any]:
    (p,) = client.get(f"/api/v1/catalogs/{catalog.id}/printers", headers=headers).json()
    return p


def test_nothing_starts_until_the_bed_is_said_clear(  # noqa: PLR0913, PLR0915, PLR0917
    client, db, gh_catalog, printer, workshop, sliced
):
    headers = auth(_owner(db, gh_catalog))
    url = f"/api/v1/printers/{workshop['id']}"
    job = sliced(("PLA", "#111111"), ("ABS", "#8C9099"))
    body = {"slice_id": str(job.id), "plate": 1}
    seen = client.post(f"{url}/check", headers=headers, json=body).json()
    # By material and then colour: the black PLA is in 3. Its nozzle is not.
    assert [(s["slot"], s["tool"]) for s in seen["slots"]] == [(1, 3), (2, 2)]
    assert [f["code"] for f in seen["findings"]] == ["nozzle"]
    refused = client.post(f"{url}/jobs", headers=headers, json=body)
    assert refused.status_code == 422
    body["tools"] = {"1": 1}
    sent = client.post(f"{url}/jobs", headers=headers, json=body)
    assert sent.status_code == 201, sent.text

    for _ in range(3):
        _round(db)
    assert printer.told() == []
    p = _queue(client, headers, gh_catalog)
    assert [j["status"] for j in p["jobs"]] == ["queued"]
    assert not p["bed_clear"]
    # What a printer is to print cannot be deleted under it.
    assert client.delete(f"/api/v1/slices/{job.id}", headers=headers).status_code == 409

    assert client.post(f"{url}/bed-clear", headers=headers).status_code == 204
    _round(db)
    assert printer.told() == ["/server/files/upload", "/printer/gcode/script"]
    assert b"printer_model = Snapmaker U1" in printer.uploaded[0]
    script = printer.script
    assert script.startswith(
        'SDCARD_PRINT_FILE_WITH_PARAMETERS FILENAME="Eslabon-pequeno-p1-'
    )
    assert 'MAP_TABLE="[[0, 0], [1, 1]]"' in script
    # Nothing that takes minutes is done without being asked for.
    assert 'BED_LEVEL="0"' in script
    assert 'FLOW_CALIBRATE="0"' in script
    assert 'TIME_LAPSE_CAMERA="0"' in script
    assert """FILAMENT_TYPE="['PLA', 'NONE']" """.strip() in script
    assert 'FILAMENT_USED_G="[0.43]"' in script
    assert "M104" not in script  # nothing in a file can add a command
    assert "\n" not in script
    p = _queue(client, headers, gh_catalog)
    assert (p["jobs"][0]["status"], p["bed_clear"]) == ("printing", False)
    # The word is not taken while something is on the bed.
    assert client.post(f"{url}/bed-clear", headers=headers).status_code == 409

    wants = {"bed_level": True, "flow_calibrate": True, "timelapse": True}
    client.post(f"{url}/jobs", headers=headers, json=body | wants)
    _round(db)
    printer.end("completed")
    for _ in range(3):
        _round(db)
    # Finished, with the part still on it: the second one waits.
    assert len(printer.told()) == 2
    p = _queue(client, headers, gh_catalog)
    assert [j["status"] for j in p["jobs"]] == ["queued"]
    (done,) = client.get(f"{url}/history", headers=headers).json()
    assert (done["status"], done["reported_seconds"]) == ("finished", 171)
    prints = db.scalars(select(SlicePrint).where(SlicePrint.job_id == job.id)).all()
    assert len(prints) == 1  # counted by itself
    # Its start is in the audit log, once, for whoever sent it.
    starts = select(AuditLog).where(AuditLog.action == "print.start")
    (start,) = db.scalars(starts).all()
    assert start.actor_user_id == _owner(db, gh_catalog).id
    assert start.channel is ActionChannel.SYSTEM
    assert start.details["process"] == "0.20mm"
    assert start.details["toolheads"] == {"1": 1, "2": 2}

    client.post(f"{url}/bed-clear", headers=headers)
    _round(db)
    for option in ("BED_LEVEL", "FLOW_CALIBRATE", "TIME_LAPSE_CAMERA"):
        assert f'{option}="1"' in printer.script


def test_a_print_is_paused_resumed_and_cancelled(  # noqa: PLR0913, PLR0917
    client, db, make_user, gh_catalog, printer, workshop, sliced
):
    headers = auth(_owner(db, gh_catalog))
    url = f"/api/v1/printers/{workshop['id']}"
    body = {"slice_id": str(sliced(("PLA", "#F55A7C")).id), "plate": 1}
    job = client.post(f"{url}/jobs", headers=headers, json=body).json()
    mine = f"/api/v1/print-jobs/{job['id']}"
    assert client.post(f"{mine}/pause", headers=headers).status_code == 409
    client.post(f"{url}/bed-clear", headers=headers)
    _round(db)
    _round(db)
    stranger = auth(make_user("eve"))
    assert client.post(f"{mine}/cancel", headers=stranger).status_code == 404

    def told(what: str) -> str:
        assert client.post(f"{mine}/{what}", headers=headers).json()["command"] == what
        _round(db)
        _round(db)
        jobs = _queue(client, headers, gh_catalog)["jobs"]
        return jobs[0]["status"] if jobs else "gone"

    assert told("pause") == "paused"
    assert told("resume") == "printing"
    printer.refuse["/printer/print/pause"] = "Not now"
    assert told("pause") == "printing"
    assert "Not now" in _queue(client, headers, gh_catalog)["jobs"][0]["error"]
    assert told("cancel") == "gone"
    assert printer.told()[2:] == [
        f"/printer/print/{w}" for w in ("pause", "resume", "pause", "cancel")
    ]
    (row,) = client.get(f"{url}/history", headers=headers).json()
    assert row["status"] == "cancelled"
    assert not _queue(client, headers, gh_catalog)["bed_clear"]


def test_whatever_goes_wrong_nothing_starts_twice(  # noqa: PLR0913, PLR0917
    client, db, gh_catalog, printer, workshop, sliced, monkeypatch
):
    monkeypatch.setattr(printing, "LOOKS", 1)
    headers = auth(_owner(db, gh_catalog))
    url = f"/api/v1/printers/{workshop['id']}"
    body = {"slice_id": str(sliced(("PLA", "#F55A7C")).id), "plate": 1}
    client.post(f"{url}/jobs", headers=headers, json=body)

    def clear_and_wait() -> dict[str, Any]:
        client.post(f"{url}/bed-clear", headers=headers)
        for _ in range(3):
            _round(db)
        return _queue(client, headers, gh_catalog)

    # The upload fails: it keeps its place, and the word is spent.
    printer.refuse["/server/files/upload"] = "Disk full"
    p = clear_and_wait()
    assert (p["jobs"][0]["status"], p["bed_clear"]) == ("queued", False)
    assert "Disk full" in p["jobs"][0]["error"]
    assert printer.told() == ["/server/files/upload"]

    # The filament was changed since it was sent.
    printer.refuse.clear()
    loaded = printer.objects["print_task_config"]
    loaded["filament_type"][0] = "PETG"
    p = clear_and_wait()
    assert "another material" in p["jobs"][0]["error"]
    loaded["filament_type"][0] = "PLA"

    # Somebody prints from elsewhere: the word is not kept for later.
    client.post(f"{url}/bed-clear", headers=headers)
    printer.objects["print_stats"] |= {"state": "printing", "filename": "other.gcode"}
    _round(db)
    printer.objects["print_stats"]["state"] = "complete"
    _round(db)
    p = _queue(client, headers, gh_catalog)
    assert (p["jobs"][0]["status"], p["bed_clear"]) == ("queued", False)
    assert len(printer.told()) == 1

    # The start is refused: it failed, and is not tried again.
    printer.refuse["/printer/gcode/script"] = "nozzle diameter mismatch"
    p = clear_and_wait()
    assert p["jobs"] == []
    (row,) = client.get(f"{url}/history", headers=headers).json()
    assert row["status"] == "failed"
    assert "mismatch" in row["error"]
    assert printer.told().count("/printer/gcode/script") == 1

    # The bridge died while sending: neither is that one.
    printer.refuse.clear()
    client.post(f"{url}/jobs", headers=headers, json=body)
    row = db.scalar(select(PrintJob).where(PrintJob.status == PrintStatus.QUEUED))
    row.status = PrintStatus.UPLOADING
    db.commit()
    p = clear_and_wait()
    assert p["jobs"] == []
    assert printer.told().count("/printer/gcode/script") == 1


def test_a_plate_is_judged_before_it_is_sent(  # noqa: PLR0913, PLR0917
    client, db, gh_catalog, printer, workshop, sliced
):
    del printer
    headers = auth(_owner(db, gh_catalog))
    url = f"/api/v1/printers/{workshop['id']}"

    def codes(job, **tools) -> dict[str, str]:
        body = {"slice_id": str(job.id), "plate": 1}
        body["tools"] = {k[1:]: v for k, v in tools.items()}
        found = client.post(f"{url}/check", headers=headers, json=body).json()
        return {f["code"]: f["level"] for f in found["findings"]}

    pink = ("PLA", "#F55A7C")
    assert codes(sliced(pink)) == {}
    assert codes(sliced(pink, model="Bambu Lab P1S")) == {"model": "refused"}
    assert codes(sliced(pink), t1=4) == {"nozzle": "refused", "empty": "refused"}
    assert codes(sliced(pink), t1=9) == {"no_toolhead": "refused"}
    # The mistake of a slice made for a cool plate.
    cold = sliced(pink, bed=35)
    assert codes(cold) == {"cool_bed": "warning"}
    assert codes(sliced(("PETG", None)), t1=1) == {"material": "warning"}

    body = {"slice_id": str(cold.id), "plate": 1}
    asked = client.post(f"{url}/jobs", headers=headers, json=body)
    assert asked.json()["error"]["details"]["findings"][0]["code"] == "cool_bed"
    body["accept_warnings"] = True
    first = client.post(f"{url}/jobs", headers=headers, json=body).json()
    second = client.post(f"{url}/jobs", headers=headers, json=body).json()

    def order() -> list[str]:
        return [j["id"] for j in _queue(client, headers, gh_catalog)["jobs"]]

    assert order() == [first["id"], second["id"]]
    up = client.post(
        f"/api/v1/print-jobs/{second['id']}/move",
        headers=headers,
        json={"direction": "up"},
    )
    assert up.status_code == 200
    assert order() == [second["id"], first["id"]]
    client.post(f"/api/v1/print-jobs/{second['id']}/cancel", headers=headers)
    assert order() == [first["id"]]


# --- the camera -----------------------------------------------------------------


def test_the_camera_is_looked_through_only_while_watched(  # noqa: PLR0913, PLR0917
    client, db, make_user, gh_catalog, printer, workshop, monkeypatch
):
    woken: list[str] = []
    monkeypatch.setattr(moonraker, "wake_camera", lambda a, _p, _k: woken.append(a))
    headers = auth(_owner(db, gh_catalog))
    url = f"/api/v1/printers/{workshop['id']}/camera"
    asked = "/server/files/camera/monitor.jpg"
    watcher = camera.Watcher()

    assert not watcher.round(db)
    assert client.get(url, headers=auth(make_user("eve"))).status_code == 404
    assert not watcher.round(db)  # nor does a stranger's asking wake it
    assert client.get(url, headers=headers).status_code == 204

    def shows(image: bytes, seconds: int) -> int:
        """What a member gets of a picture taken so long before."""
        printer.image = image
        printer.taken = {
            "date": "Mon, 05 Jan 2026 10:00:30 GMT",
            "last-modified": f"Mon, 05 Jan 2026 10:00:{30 - seconds} GMT",
        }
        assert watcher.round(db)
        db.expire_all()
        return client.get(url, headers=headers).status_code

    whole = b"\xff\xd8 picture \xff\xd9"
    assert shows(whole, 20) == 204  # from another day's watching
    assert shows(whole[:-4], 0) == 204  # half written
    assert shows(whole, 0) == 200
    got = client.get(url, headers=headers)
    assert got.content == whole
    assert got.headers["content-type"] == "image/jpeg"
    assert woken == [ADDRESS]  # once, not for every picture

    # Nobody asks any more: it stops looking and keeps nothing.
    frame = db.get(PrinterFrame, uuid.UUID(workshop["id"]))
    frame.wanted_until = utcnow() - dt.timedelta(seconds=1)
    db.commit()
    before = len(printer.asked)
    assert not watcher.round(db)
    db.expire_all()
    assert frame.image is None
    assert ("GET", asked) not in printer.asked[before:]

    def none(_a: str, _p: int, _k: str | None) -> None:
        msg = "The printer has no camera to look through."
        raise PrinterError(msg)

    monkeypatch.setattr(moonraker, "wake_camera", none)
    client.get(url, headers=headers)
    watcher.round(db)
    db.expire_all()
    refused = client.get(url, headers=headers)
    assert refused.status_code == 503
    assert "no camera" in refused.json()["error"]["message"]


def test_a_u1_is_asked_for_its_camera_as_its_app_does():
    heard: list[dict[str, Any]] = []

    def talk(ws) -> None:
        for raw in ws:
            heard.append(json.loads(raw))
            ws.send(json.dumps({"method": "notify_proc_stat_update"}))
            ws.send(json.dumps({"id": 1, "result": {"state": "success"}}))

    with serve(talk, "127.0.0.1", 0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        port = server.socket.getsockname()[1]
        moonraker.wake_camera("127.0.0.1", port, None)
        server.shutdown()
    assert [h["method"] for h in heard] == ["camera.start_monitor"]
    with pytest.raises(PrinterError):
        moonraker.wake_camera("127.0.0.1", port, None)


def test_a_print_leads_back_to_what_was_sliced(  # noqa: PLR0913, PLR0917
    client, db, make_user, gh_catalog, printer, workshop, sliced
):
    del printer
    headers = auth(_owner(db, gh_catalog))
    url = f"/api/v1/printers/{workshop['id']}"
    project = Project(catalog_id=gh_catalog.id, path="chains/link", title="Link")
    db.add(project)
    db.flush()
    file = ProjectFile(
        project_id=project.id,
        rel_path="link.3mf",
        kind=FileKind.PRINT,
        size_bytes=1,
        content_hash="0" * 64,
        storage_key="x",
        origin=FileOrigin.UPLOAD,
    )
    db.add(file)
    db.flush()
    job = sliced(("PLA", "#F55A7C"))
    job.project_id, job.project_file_id = project.id, file.id
    db.commit()
    body = {"slice_id": str(job.id), "plate": 1}
    sent = client.post(f"{url}/jobs", headers=headers, json=body).json()
    assert (sent["file_kind"], sent["file_id"]) == ("project", str(file.id))
    client.post(f"/api/v1/print-jobs/{sent['id']}/cancel", headers=headers)

    prints = f"/api/v1/projects/{project.id}/prints"
    (row,) = client.get(prints, headers=headers).json()
    assert (row["id"], row["printer"]) == (sent["id"], "Workshop")
    assert client.get(prints, headers=auth(make_user("eve"))).status_code == 404

    # Its slice deleted, there is still the project.
    client.delete(f"/api/v1/slices/{job.id}", headers=headers)
    (row,) = client.get(f"{url}/history", headers=headers).json()
    assert (row["slice_id"], row["file_id"]) == (None, None)
    assert row["project_path"] == "chains/link"
    # And the printer removed, the project still tells of it.
    client.delete(url, headers=headers)
    assert len(client.get(prints, headers=headers).json()) == 1
    project.active = False
    db.commit()
    assert client.get(prints, headers=headers).status_code == 404


# --- pictures -------------------------------------------------------------------


def test_a_print_keeps_the_picture_it_was_sent_with(  # noqa: PLR0913, PLR0917
    client, db, make_user, gh_catalog, printer, workshop, sliced
):
    headers = auth(_owner(db, gh_catalog))
    url = f"/api/v1/printers/{workshop['id']}"
    body = {"slice_id": str(sliced(("PLA", "#F55A7C")).id), "plate": 1}

    def send(picture: bytes | None):
        said = (
            {} if picture is None else {"picture": base64.b64encode(picture).decode()}
        )
        return client.post(f"{url}/jobs", headers=headers, json=body | said)

    assert send(b"<svg onload=alert(1)>").status_code == 422
    assert send(PNG + b"x" * 300_000).status_code == 422
    job = send(PNG + b"link").json()
    assert job["has_picture"]
    assert not send(None).json()["has_picture"]
    picture = f"/api/v1/print-jobs/{job['id']}/picture"
    got = client.get(picture, headers=headers)
    assert got.content == PNG + b"link"
    assert got.headers["content-type"] == "image/png"
    assert got.headers["x-content-type-options"] == "nosniff"
    assert client.get(picture, headers=auth(make_user("eve"))).status_code == 404

    # Printing, it is told by its name; its file is not asked for another.
    printer.thumbnails = [{"width": 96, "size": 9, "relative_path": ".thumbs/a.png"}]
    client.post(f"{url}/bed-clear", headers=headers)
    _round(db)
    _round(db)
    p = _queue(client, headers, gh_catalog)
    assert p["status"]["job"] == p["jobs"][0]["filename"]
    assert not p["has_picture"]


def test_a_print_from_elsewhere_shows_its_files_own_picture(
    client, db, gh_catalog, printer, workshop
):
    headers = auth(_owner(db, gh_catalog))
    picture = f"/api/v1/printers/{workshop['id']}/picture"

    def prints(name: str, *thumbnails: dict[str, Any]) -> dict[str, Any]:
        printer.objects["print_stats"] |= {"state": "printing", "filename": name}
        printer.thumbnails = list(thumbnails)
        for _ in range(3):
            _round(db)
        return _queue(client, headers, gh_catalog)

    small = {"width": 48, "size": 9, "relative_path": ".thumbs/s.png"}
    large = {"width": 300, "size": 9, "relative_path": ".thumbs/l.png"}
    huge = {"width": 2000, "size": 9, "relative_path": ".thumbs/h.png"}
    assert prints("toys/cat.gcode", small, large, huge)["has_picture"]
    shown = client.get(picture, headers=headers).content
    assert shown == PNG + b"/server/files/gcodes/toys/.thumbs/l.png"
    fetched = [p for _, p in printer.asked if p.startswith("/server/files/gcodes/")]
    assert len(fetched) == 1  # not at every look

    # The next one has none, and is not shown the last one's.
    assert not prints("dog.gcode")["has_picture"]
    assert client.get(picture, headers=headers).status_code == 404
    away = {"width": 48, "size": 9, "relative_path": "../../config/moonraker.png"}
    assert not prints("fox.gcode", away)["has_picture"]
