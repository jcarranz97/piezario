"""Bambu Lab printers: recognising, adding and watching them (IR-007)."""

import contextlib
import copy
import datetime as dt
import ssl
from concurrent.futures import ThreadPoolExecutor

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import select

from app.catalogs.models import CatalogMember
from app.config import settings
from app.models import utcnow
from app.printers import bambu, bridge, gcode, queue
from app.printers.errors import PrinterError
from app.printers.models import Printer, PrinterKind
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

    def __init__(self, *made_with) -> None:
        self.made_with = made_with
        self.closed = False
        FakeLink.made.append(made_with)

    def look(self):
        if FakeLink.failing:
            raise PrinterError(FakeLink.failing)
        return bambu.status_of(REPORT), bambu.identity_of(SERIAL, REPORT, INFO)

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def pem(monkeypatch) -> str:
    shown, _key = _certificate()
    monkeypatch.setattr(bambu, "certificate", lambda *_at: shown)
    monkeypatch.setattr(bambu, "Link", FakeLink)
    monkeypatch.setattr(FakeLink, "made", [])
    monkeypatch.setattr(FakeLink, "failing", None)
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
        bridge.tend(db, answer)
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

    # Its camera and its prints come later; it says so, and nothing breaks.
    camera = client.get(f"/api/v1/printers/{p['id']}/camera", headers=headers)
    assert camera.status_code == 503
    row = db.scalar(select(Printer))
    (finding,) = queue.judge(gcode.Made("Bambu Lab P1S", 0.4, 55), row, [], {})
    assert (finding.level, finding.code) == ("refused", "only_watched")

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
