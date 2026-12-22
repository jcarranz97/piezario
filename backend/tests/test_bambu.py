"""Bambu Lab printers: recognising, adding and watching them (IR-007)."""

import contextlib
import copy
import datetime as dt
import io
import itertools
import json
import ssl
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import select

from app import storage
from app.audit_log.models import ActionChannel
from app.catalogs.models import CatalogMember
from app.config import settings
from app.jobs.models import JobStatus
from app.models import utcnow
from app.printers import bambu, bridge, gcode
from app.printers.common import PrinterError
from app.printers.models import Printer, PrinterKind, PrintJob
from app.slicing.models import SliceJob, SliceJobFile, SlicerStatus, SlicerVersion
from app.users.models import User
from tests.conftest import auth

ADDRESS = "192.168.7.30"
SERIAL = "01P00TEST000001"
CODE = "c0de1234"

# As a P1S with an AMS 2 Pro says it, less what is not looked at.
REPORT = {
    "gcode_state": "RUNNING",
    "print_error": 0,
    "subtask_name": "name-tag",
    "gcode_file": "name-tag.gcode.3mf",
    "mc_percent": 40,
    "mc_remaining_time": 25,
    "layer_num": 12,
    "total_layer_num": 30,
    "nozzle_diameter": "0.4",
    "nozzle_temper": 219.5,
    "nozzle_target_temper": 220,
    "bed_temper": 54.9,
    "bed_target_temper": 55,
    "ams": {
        "ams": [
            {
                "id": "0",
                "tray": [
                    {"id": "0", "tray_type": "PLA", "tray_color": "3f8e43FF"},
                    {"id": "1"},
                    {"id": "2", "tray_type": "PETG", "tray_color": "FF9016FF"},
                    {"id": "3"},
                ],
            }
        ],
        "tray_exist_bits": "5",
        "tray_now": "2",
    },
}
INFO = {
    "module": [
        {"name": "ota", "product_name": "Bambu Lab P1S", "sw_ver": "01.11.00.00"},
        {"name": "n3f/0", "product_name": "AMS 2 Pro (1)", "sw_ver": "03.00.21.29"},
    ]
}


def _certificate(serial: str = SERIAL, maker: str = "BBL CA") -> tuple[str, str]:
    """A certificate as the maker signs them, and its key."""
    key = ec.generate_private_key(ec.SECP256R1())

    def named(name: str) -> x509.Name:
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])

    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(named(serial))
        .issuer_name(named(maker))
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .sign(ec.generate_private_key(ec.SECP256R1()), hashes.SHA256())
    )
    return (
        cert.public_bytes(serialization.Encoding.PEM).decode(),
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode(),
    )


class FakeLink:
    """A connection that is open, or fails as told."""

    made: list[tuple[str, int, str, str]] = []  # noqa: RUF012
    failing: str | None = None
    refusing: str | None = None
    told: list[tuple[str, dict[str, Any]]] = []  # noqa: RUF012
    report: dict[str, Any] = REPORT

    def __init__(self, *made_with) -> None:
        self.made_with = made_with
        self.closed = False
        FakeLink.made.append(made_with)

    def look(self):
        if FakeLink.failing:
            raise PrinterError(FakeLink.failing)
        return (
            bambu.status_of(self.report),
            bambu.identity_of(SERIAL, self.report, INFO),
        )

    def raw(self):
        return {k: self.report.get(k) for k in REPORT}

    def tell(self, command, **said) -> None:
        FakeLink.told.append((command, said))
        if FakeLink.refusing:
            raise PrinterError(FakeLink.refusing)

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def pem(monkeypatch) -> str:
    shown, _key = _certificate()
    monkeypatch.setattr(bambu, "certificate", lambda *_at: shown)
    monkeypatch.setattr(bambu, "Link", FakeLink)
    monkeypatch.setattr(FakeLink, "made", [])
    monkeypatch.setattr(FakeLink, "failing", None)
    monkeypatch.setattr(FakeLink, "refusing", None)
    monkeypatch.setattr(FakeLink, "told", [])
    monkeypatch.setattr(FakeLink, "report", copy.deepcopy(REPORT))
    monkeypatch.setattr(bambu, "REST", 0)
    return shown


def _owner(db, catalog) -> User:
    return db.scalar(
        select(User)
        .join(CatalogMember, CatalogMember.user_id == User.id)
        .where(CatalogMember.catalog_id == catalog.id)
    )


def _round(db, links) -> None:
    for target in bridge.targets(db, {}):
        answer = bridge.ask(target, bridge.Estimates(), links)
        bridge.record(db, answer)
        db.commit()
        bridge.tend(db, answer, links)
    db.expire_all()


def test_a_p1s_tells_how_it_is(client, db, gh_catalog, pem):
    headers = auth(_owner(db, gh_catalog))
    url = f"/api/v1/catalogs/{gh_catalog.id}/printers"
    body = {"kind": "bambu", "address": ADDRESS}
    assert client.post(url, headers=headers, json=body).status_code == 422
    added = client.post(url, headers=headers, json=body | {"api_key": f" {CODE} "})
    assert added.status_code == 201, added.text
    assert (added.json()["kind"], added.json()["port"]) == ("bambu", 8883)
    assert CODE not in added.text

    links = bambu.Links()
    _round(db, links)
    _round(db, links)
    assert FakeLink.made == [(ADDRESS, 8883, CODE, pem)]  # one, kept open
    (p,) = client.get(url, headers=headers).json()
    assert (p["name"], p["model"], p["serial"], p["firmware"], p["nozzles"]) == (
        "Bambu Lab P1S",
        "Bambu Lab P1S",
        SERIAL,
        "01.11.00.00",
        [0.4],
    )
    s = p["status"]
    assert (p["state"], s["job"], s["progress"]) == ("printing", "name-tag", 0.4)
    assert (s["remaining"], s["layer"], s["layers"]) == (1500, 12, 30)
    assert s["nozzle"] == {"diameter": 0.4, "temperature": 219.5, "target": 220}
    assert [h["filament"] for h in s["toolheads"]] == [
        {"type": "PLA", "color": "#3F8E43"},
        None,
        {"type": "PETG", "color": "#FF9016"},
        None,
    ]
    assert [h["tool"] for h in s["toolheads"] if h["active"]] == [3]

    row = db.scalar(select(Printer))
    client.delete(f"/api/v1/printers/{p['id']}", headers=headers)
    db.refresh(row)
    assert (row.credentials, row.certificate) == (None, None)


def test_the_code_only_goes_to_the_printer_first_met(
    client, db, gh_catalog, pem, monkeypatch
):
    headers = auth(_owner(db, gh_catalog))
    url = f"/api/v1/catalogs/{gh_catalog.id}/printers"
    client.post(
        url,
        headers=headers,
        json={"kind": "bambu", "address": ADDRESS, "api_key": CODE},
    )
    FakeLink.failing = "The printer refuses the access code."
    links = bambu.Links()
    _round(db, links)
    (p,) = client.get(url, headers=headers).json()
    assert (p["state"], p["contact_error"]) == ("offline", FakeLink.failing)
    monkeypatch.setattr(bambu, "certificate", lambda *_at: _certificate()[0])
    FakeLink.failing = None
    client.patch(
        f"/api/v1/printers/{p['id']}", headers=headers, json={"api_key": "c0rrect"}
    )
    _round(db, links)
    assert [made[3] for made in FakeLink.made] == [pem, pem]
    assert FakeLink.made[1][2] == "c0rrect"


def test_only_one_certificate_will_do(tmp_path):
    (mine, key), (other, _key) = _certificate(), _certificate()
    (tmp_path / "c.pem").write_text(mine)
    (tmp_path / "k.pem").write_text(key)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(tmp_path / "c.pem", tmp_path / "k.pem")

    def shake(pem: str) -> None:
        a, b, c, d = (ssl.MemoryBIO() for _ in range(4))
        near = bambu.only(pem).wrap_bio(a, b)
        far = server.wrap_bio(c, d, server_side=True)
        for _ in range(4):
            for side in (near, far):
                with contextlib.suppress(ssl.SSLWantReadError):
                    side.do_handshake()
                c.write(b.read())
                a.write(d.read())
        near.do_handshake()

    shake(mine)
    with pytest.raises(ssl.SSLCertVerificationError):
        shake(other)


def test_a_certificate_names_its_printer(monkeypatch):
    pem, _key = _certificate()
    monkeypatch.setattr(bambu, "certificate", lambda *_at: pem)
    i = bambu.recognise(ADDRESS)
    assert (i.model, i.serial) == ("Bambu Lab P1S", SERIAL)
    for bad in (_certificate(maker="Somebody")[0], "nonsense"):
        with pytest.raises(PrinterError):
            bambu.serial_of(bad)


def test_a_scan_recognises_it_without_its_code(
    client, db, gh_catalog, pem, monkeypatch
):
    del pem
    headers = auth(_owner(db, gh_catalog))
    monkeypatch.setattr(settings, "PRINTER_SUBNETS", ["192.168.7.0/27"])
    monkeypatch.setattr(bridge, "_open", lambda *at: at == (ADDRESS, 8883))
    scan = client.post(
        f"/api/v1/catalogs/{gh_catalog.id}/printer-scans", headers=headers
    ).json()
    with ThreadPoolExecutor(2) as pool:
        bridge.run_scan(db, pool)
    done = client.get(f"/api/v1/printer-scans/{scan['id']}", headers=headers).json()
    (found,) = done["found"]
    assert (found["kind"], found["port"], found["model"]) == (
        PrinterKind.BAMBU,
        8883,
        "Bambu Lab P1S",
    )
    assert FakeLink.made == []


def test_what_changed_is_added_to_what_is_known():
    known = copy.deepcopy(REPORT)
    bambu.merge(known, {"mc_percent": 41, "bed_temper": 55.1})
    # Slot 3 is emptied: it goes on saying what it held, the bits do not.
    bambu.merge(known, {"ams": {"tray_exist_bits": "1", "tray_now": "0"}})
    bambu.merge(
        known, {"ams": {"ams": [{"id": "0", "tray": [{"id": "0", "remain": 5}]}]}}
    )
    s = bambu.status_of(known)
    assert (s["progress"], s["bed"]["temperature"]) == (0.41, 55.1)
    assert [bool(h["filament"]) for h in s["toolheads"]] == [True, False, False, False]
    assert s["toolheads"][0]["filament"] == {"type": "PLA", "color": "#3F8E43"}
    assert s["layer"] == 12


@pytest.mark.parametrize(
    ("said", "fault", "state", "error"),
    [
        ("IDLE", 0, "idle", None),
        ("PREPARE", 0, "printing", None),
        ("PAUSE", 0x03008004, "paused", "0300-8004"),
        ("FINISH", 0, "finished", None),
        ("FAILED", 0x0300400C, "idle", None),  # somebody cancelled it
        ("FAILED", 0, "idle", None),
        ("FAILED", 0x05004003, "error", "0500-4003"),
    ],
)
def test_its_states_are_ours(said, fault, state, error):
    s = bambu.status_of(REPORT | {"gcode_state": said, "print_error": fault})
    assert s["state"] == state
    assert (error in s["error"]) if error else (s["error"] is None)


def test_watching_sends_only_questions():
    assert [next(iter(q.values()))["command"] for q in bambu.QUESTIONS] == [
        "pushall",
        "get_version",
    ]


def test_a_printer_not_told_from_lately_is_offline(client, db, gh_catalog, pem):
    del pem
    headers = auth(_owner(db, gh_catalog))
    url = f"/api/v1/catalogs/{gh_catalog.id}/printers"
    client.post(
        url,
        headers=headers,
        json={"kind": "bambu", "address": ADDRESS, "api_key": CODE},
    )
    links = bambu.Links()
    _round(db, links)
    FakeLink.failing = "The printer does not answer."
    db.scalar(select(Printer)).status_at = utcnow() - dt.timedelta(minutes=1)
    db.commit()
    _round(db, links)
    (p,) = client.get(url, headers=headers).json()
    assert (p["state"], p["status"]["job"]) == ("offline", "name-tag")


GCODE = "; printer_model = Bambu Lab P1S\n; nozzle_diameter = 0.4\nG28\n"


@pytest.fixture
def ready(client, db, gh_catalog, pem, monkeypatch):
    """A P1S with nothing to do, a slice for it, and what is written to it."""
    del pem
    FakeLink.report |= {"gcode_state": "IDLE", "subtask_name": ""}
    written: list[tuple[str, bytes]] = []

    def put(_address, _code, _pem, source, filename):
        written.append((filename, source.read()))

    monkeypatch.setattr(bambu, "put", put)
    version = SlicerVersion(
        family="bambu-studio", version="1", status=SlicerStatus.ACTIVE
    )
    db.add(version)
    db.flush()
    whole = io.BytesIO()
    with zipfile.ZipFile(whole, "w") as z:
        z.writestr("Metadata/plate_2.gcode", GCODE)
        z.writestr(
            "Metadata/project_settings.config",
            json.dumps({"filament_colour": ["#1", "#2", "#3", "#4"]}),
        )
    plate = {
        "plate": 2,
        "names": ["Tag"],
        "seconds": 600,
        # The second and third of the file's four filaments.
        "filaments": [
            {"slot": 2, "type": "PETG", "color": "#FF9016", "grams": 1.0},
            {"slot": 3, "type": "PLA", "color": "#3F8E43", "grams": 2.0},
        ],
    }
    job = SliceJob(
        catalog_id=gh_catalog.id,
        input_name="Tag.3mf",
        family=version.family,
        slicer_version_id=version.id,
        presets={"process": {"ref": "x", "name": "0.20mm"}},
        channel=ActionChannel.WEB,
        cache_key=uuid.uuid4().hex,
        status=JobStatus.DONE,
        summary={"sliced": True, "plates": 2, "per_plate": [plate]},
    )
    db.add(job)
    db.flush()
    for name, data in (
        ("Tag.gcode.3mf", whole.getvalue()),
        ("plate_2.gcode", GCODE.encode()),
    ):
        sha, key = storage.save_bytes(data, gh_catalog.id)
        db.add(
            SliceJobFile(
                job_id=job.id,
                rel_path=name,
                size_bytes=len(data),
                content_hash=sha,
                storage_key=key,
            )
        )
    db.commit()
    headers = auth(_owner(db, gh_catalog))
    p = client.post(
        f"/api/v1/catalogs/{gh_catalog.id}/printers",
        headers=headers,
        json={"kind": "bambu", "address": ADDRESS, "api_key": CODE},
    ).json()
    links = bambu.Links()
    _round(db, links)
    url = f"/api/v1/printers/{p['id']}"

    def send() -> None:
        sent = client.post(
            f"{url}/jobs", headers=headers, json={"slice_id": str(job.id), "plate": 2}
        )
        assert sent.status_code == 201, sent.text

    def clear() -> int:
        return client.post(f"{url}/bed-clear", headers=headers).status_code

    def ask(what: str) -> None:
        db.expire_all()
        (row,) = db.scalars(select(PrintJob)).all()
        r = client.post(f"/api/v1/print-jobs/{row.id}/{what}", headers=headers)
        assert r.status_code == 200, r.text

    def latest() -> PrintJob:
        db.expire_all()
        return db.scalars(select(PrintJob).order_by(PrintJob.created_at.desc())).first()

    return SimpleNamespace(
        whole=whole.getvalue(),
        written=written,
        send=send,
        clear=clear,
        ask=ask,
        latest=latest,
        round=lambda: _round(db, links),
        db=db,
    )


def _printing(ready) -> str:
    """Send the plate, start it, and have the printer show it."""
    ready.send()
    ready.clear()
    ready.round()
    name = ready.latest().filename
    FakeLink.report |= {"gcode_state": "RUNNING", "subtask_name": name}
    ready.round()
    return name


def test_a_plate_is_printed_from_the_slots_that_hold_it(ready):
    ready.send()
    for _ in range(3):
        ready.round()
    assert (ready.written, FakeLink.told) == ([], [])  # not until the bed is clear
    assert ready.clear() == 204
    ready.round()
    ((name, data),) = ready.written
    assert data == ready.whole  # with every plate, as it wants it
    assert name.endswith(".gcode.3mf")
    ((command, said),) = FakeLink.told
    assert command == "project_file"
    assert (said["url"], said["param"], said["subtask_name"]) == (
        f"ftp:///{name}",
        "Metadata/plate_2.gcode",
        name,
    )
    # One for each filament of the file: PETG is in slot 3 and PLA in 1.
    assert (said["use_ams"], said["ams_mapping"]) == (True, [-1, 2, 0, -1])
    # Nothing that takes minutes is done without being asked for.
    assert not any(said[k] for k in ("bed_levelling", "flow_cali", "timelapse"))
    assert ready.latest().status == "printing"


def test_the_print_before_is_not_taken_for_this_one(ready):
    ready.send()
    ready.clear()
    ready.round()
    name = ready.latest().filename
    # It took the name but still says how the last one ended.
    for old in ("FINISH", "FAILED"):
        FakeLink.report |= {"gcode_state": old, "subtask_name": name}
        ready.round()
        assert ready.latest().status == "printing"
    FakeLink.report |= {"gcode_state": "PREPARE"}
    ready.round()
    FakeLink.report |= {"gcode_state": "FINISH"}
    ready.send()
    ready.clear()  # refused: the first is not over yet for the platform
    ready.round()
    rows = ready.db.scalars(select(PrintJob).order_by(PrintJob.created_at)).all()
    assert [r.status.value for r in rows] == ["finished", "queued"]
    assert rows[0].reported_seconds is not None
    for _ in range(3):
        ready.round()
    assert len(FakeLink.told) == 1  # the part is still on the bed


def test_one_that_never_shows_up_has_failed(ready):
    ready.send()
    ready.clear()
    ready.round()
    ready.round()
    job = ready.latest()
    assert job.status == "printing"
    job.started_at = utcnow() - dt.timedelta(minutes=4)
    ready.db.commit()
    ready.round()
    assert ready.latest().status == "failed"
    ready.round()
    assert len(FakeLink.told) == 1


def test_a_refusal_is_told_and_starts_nothing_else(ready, monkeypatch):
    monkeypatch.setattr("app.printers.printing.LOOKS", 1)
    FakeLink.refusing = "The printer refused: turn on Developer mode."
    ready.send()
    ready.clear()
    ready.round()
    job = ready.latest()
    assert (job.status, job.error) == ("failed", FakeLink.refusing)
    ready.round()
    assert len(FakeLink.told) == 1


@pytest.mark.parametrize(
    ("fault", "ends"), [(0x0300400C, "cancelled"), (0, "cancelled"), (7, "failed")]
)
def test_it_is_paused_resumed_and_stopped(ready, fault, ends):
    _printing(ready)
    ready.ask("pause")
    ready.round()
    FakeLink.report |= {"gcode_state": "PAUSE"}
    ready.round()
    assert ready.latest().status == "paused"
    ready.ask("resume")
    ready.round()
    FakeLink.report |= {"gcode_state": "RUNNING"}
    ready.round()
    ready.ask("cancel")
    ready.round()
    assert [c for c, _said in FakeLink.told] == [
        "project_file",
        "pause",
        "resume",
        "stop",
    ]
    FakeLink.report |= {"gcode_state": "FAILED", "print_error": fault}
    ready.round()
    assert ready.latest().status == ends


def _told_link() -> tuple[Any, list[dict[str, Any]]]:
    """A real connection, but for the network."""
    link: Any = bambu.Link.__new__(bambu.Link)
    sent: list[dict[str, Any]] = []
    link.serial = SERIAL
    link._lock = threading.Lock()  # noqa: SLF001
    link._answered = threading.Condition(link._lock)  # noqa: SLF001
    link._answers, link._report, link._info = {}, {}, {}  # noqa: SLF001
    link._numbers = itertools.count(1000)  # noqa: SLF001
    link._told = threading.Event()  # noqa: SLF001
    link._told.set()  # noqa: SLF001
    link._client = SimpleNamespace(  # noqa: SLF001
        publish=lambda _topic, text: sent.append(json.loads(text))
    )
    return link, sent


def _hears(link, **said) -> None:
    link._heard(None, None, SimpleNamespace(payload=json.dumps({"print": said})))  # noqa: SLF001


def test_an_answer_is_not_mistaken_for_its_state(monkeypatch):
    monkeypatch.setattr(bambu, "ANSWER", 0.05)
    link, sent = _told_link()
    _hears(link, command="push_status", gcode_state="FINISH", subtask_name="old")
    ack = {"command": "project_file", "subtask_name": "new"}
    _hears(link, **ack, sequence_id="1000", result="success")
    assert link.raw()["subtask_name"] == "old"
    link.tell("project_file", subtask_name="new")
    assert sent[0]["print"]["command"] == "project_file"
    link.tell("pause")  # says nothing: that is not a no
    _hears(
        link,
        command="stop",
        sequence_id="1002",
        result="failed",
        reason="mqtt message verify failed",
    )
    with pytest.raises(PrinterError, match="Developer mode"):
        link.tell("stop")


@pytest.mark.parametrize(
    ("tools", "filaments", "slots"),
    [({1: 3}, 1, [2]), ({2: 1}, 4, [-1, 0, -1, -1]), ({3: 8}, 0, [-1, -1, 7])],
)
def test_every_filament_of_the_file_has_its_place(tools, filaments, slots):
    assert bambu.mapping(tools, filaments) == slots


def test_a_slow_printer_does_not_hold_up_the_others(monkeypatch):
    release, seen = threading.Event(), []

    def tend(_db, answer, _links) -> None:
        seen.append(answer.target.id)
        if answer.target.id == "slow":
            release.wait(5)

    monkeypatch.setattr(bridge, "tend", tend)
    tending = bridge.Tending(bambu.Links())

    def answer(key: str) -> Any:
        return SimpleNamespace(target=SimpleNamespace(id=key))

    for key in ("slow", "slow", "quick"):
        tending.see_to(answer(key))
    for _ in range(100):
        if "quick" in seen:
            break
        time.sleep(0.01)
    release.set()
    tending.close()
    assert sorted(seen) == ["quick", "slow"]


def test_the_bed_is_as_warm_as_its_plate_asks():
    text = (
        GCODE + "; cool_plate_temp_initial_layer = 35,35\n"
        "; textured_plate_temp_initial_layer = 65,70\n; curr_bed_type = {}\n"
    )

    def bed(plate: str) -> int | None:
        data = text.format(plate).encode()
        return gcode.read(io.BytesIO(data), len(data)).bed

    assert (bed("Textured PEI Plate"), bed("Cool Plate"), bed("Odd")) == (65, 35, None)
