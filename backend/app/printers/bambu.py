"""Reading a Bambu Lab printer over the local network (IR-007).

It talks over MQTT, on a connection that stays open: a P1 or an A1 tells
everything once when asked, then only what changes. Two questions are all
that is ever sent from here, so this half cannot make a printer do
anything. Bambu's cloud is never used.

Its certificate is its own maker's, not one a system trusts, but it names
the printer's serial. The first one seen is kept, and the access code is
sent to nobody who cannot show that same one.
"""

import json
import logging
import re
import ssl
import threading
import time
import uuid
from typing import Any

import paho.mqtt.client as mqtt
from cryptography import x509
from cryptography.x509.oid import NameOID
from paho.mqtt.enums import CallbackAPIVersion

from app.printers.errors import Identity, PrinterError

logger = logging.getLogger(__name__)

PORT = 8883
USER = "bblp"
TIMEOUT = 4.0
KEEPALIVE = 20  # seconds; one that went away is noticed in half as much more
FULL_EVERY = 600.0  # seconds; asking a P1 for everything often slows it down
MAKER = "BBL"
QUESTIONS: tuple[dict[str, Any], ...] = (
    {"pushing": {"sequence_id": "1", "command": "pushall"}},
    {"info": {"sequence_id": "2", "command": "get_version"}},
)
STATES = {
    "IDLE": "idle",
    "PREPARE": "printing",
    "SLICING": "printing",
    "RUNNING": "printing",
    "PAUSE": "paused",
    "FINISH": "finished",
    "FAILED": "error",
}
CANCELLED = 0x0300400C  # "the task was cancelled": somebody's wish, no fault
UNITS = 4  # filament units of four slots, numbered from 0
SLOTS = 4
# What a serial number starts with, for a printer not asked yet.
MODELS = {
    "00M": "Bambu Lab X1 Carbon",
    "00W": "Bambu Lab X1",
    "03W": "Bambu Lab X1E",
    "01S": "Bambu Lab P1P",
    "01P": "Bambu Lab P1S",
    "030": "Bambu Lab A1 mini",
    "039": "Bambu Lab A1",
}
_SERIAL = re.compile(r"[A-Z0-9]{8,40}")


# --- who it is ------------------------------------------------------------------


def certificate(address: str, port: int = PORT) -> str:
    """The certificate it shows, before being told anything."""
    try:
        return ssl.get_server_certificate((address, port), timeout=TIMEOUT)
    except (OSError, ValueError) as exc:
        msg = "The printer does not answer."
        raise PrinterError(msg) from exc


def serial_of(pem: str) -> str:
    """The serial number a Bambu Lab printer's certificate is made out to."""
    try:
        cert = x509.load_pem_x509_certificate(pem.encode())
        maker = cert.issuer.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value
        serial = str(cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value)
    except (ValueError, IndexError) as exc:
        msg = "That is not a Bambu Lab printer."
        raise PrinterError(msg) from exc
    if not str(maker).startswith(MAKER) or not _SERIAL.fullmatch(serial):
        msg = "That is not a Bambu Lab printer."
        raise PrinterError(msg)
    return serial


def recognise(address: str) -> Identity:
    """What can be known of a printer without its access code."""
    serial = serial_of(certificate(address))
    model = MODELS.get(serial[:3], "Bambu Lab")
    return Identity(model, model, serial, None, [])


def only(pem: str) -> ssl.SSLContext:
    """TLS with whoever holds this certificate, and nobody else."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False  # it is made out to a serial, not an address
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    context.load_verify_locations(cadata=pem)
    return context


# --- what it says ---------------------------------------------------------------


def merge(known: dict[str, Any], news: dict[str, Any]) -> None:
    """Take in a report, which may hold only what changed."""
    for key, value in news.items():
        old = known.get(key)
        if isinstance(old, dict) and isinstance(value, dict):
            merge(old, value)
        elif isinstance(old, list) and _numbered(old) and _numbered(value):
            by_id = {item["id"]: item for item in old}
            for item in value:
                if item["id"] in by_id:
                    merge(by_id[item["id"]], item)
                else:
                    old.append(item)
        else:
            known[key] = value


def _numbered(value: object) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and all(isinstance(v, dict) and "id" in v for v in value)
    )


def _number(value: object) -> float | None:
    """A number, which it writes as text as often as not."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _whole(value: object, base: int = 10) -> int:
    try:
        return int(str(value), base)
    except ValueError:
        return 0


def _slots(report: dict[str, Any], nozzle: float | None) -> list[dict[str, Any]]:
    """The slots of its filament units, numbered on from one to the next."""
    ams = report.get("ams") or {}
    # A slot emptied keeps what it held in a partial report; these bits do not.
    filled = _whole(ams.get("tray_exist_bits"), 16)
    feeding = _whole(ams.get("tray_now", 255))
    out: list[dict[str, Any]] = []
    for unit in ams.get("ams") or []:
        n = _whole(unit.get("id"))
        if n >= UNITS:
            continue
        trays = {_whole(t.get("id")): t for t in unit.get("tray") or []}
        for m in range(SLOTS):
            at = n * SLOTS + m
            tray = trays.get(m) or {}
            colour = str(tray.get("tray_color") or "")
            out.append(
                {
                    "tool": at + 1,
                    "nozzle": nozzle,
                    "temperature": None,
                    "target": None,
                    "active": at == feeding,
                    "filament": {
                        "type": str(tray.get("tray_type") or "") or None,
                        "color": f"#{colour[:6].upper()}"
                        if re.fullmatch(r"[0-9A-Fa-f]{6,8}", colour)
                        else None,
                    }
                    if filled >> at & 1
                    else None,
                }
            )
    return sorted(out, key=lambda s: s["tool"])


def status_of(report: dict[str, Any]) -> dict[str, Any]:
    """Its state, in the shape every kind of printer is shown in."""
    state = STATES.get(str(report.get("gcode_state")), "idle")
    fault = _whole(report.get("print_error"))
    if fault == CANCELLED:
        fault = 0
    if state == "error" and not fault:
        state = "idle"  # it stays "failed" long after a print was cancelled
    busy = state in {"printing", "paused"}
    percent = _number(report.get("mc_percent"))
    minutes = _number(report.get("mc_remaining_time"))
    nozzle = _number(report.get("nozzle_diameter"))
    layers = _whole(report.get("total_layer_num"))
    return {
        "state": state,
        "error": f"Error {fault >> 16:04X}-{fault & 0xFFFF:04X}. "
        "The printer's screen says what to do."
        if fault
        else None,
        "job": str(report.get("subtask_name") or report.get("gcode_file") or "")
        or None,
        "progress": percent / 100 if percent is not None else None,
        "elapsed": None,
        "remaining": round(minutes * 60) if busy and minutes else None,
        "layer": _whole(report.get("layer_num")) if layers else None,
        "layers": layers or None,
        "bed": {
            "temperature": _number(report.get("bed_temper")),
            "target": _number(report.get("bed_target_temper")),
        },
        # One nozzle for all its slots, unlike a printer with toolheads.
        "nozzle": {
            "diameter": nozzle,
            "temperature": _number(report.get("nozzle_temper")),
            "target": _number(report.get("nozzle_target_temper")),
        },
        "toolheads": _slots(report, nozzle),
    }


def identity_of(
    serial: str, report: dict[str, Any], info: dict[str, Any]
) -> Identity | None:
    """What it is, once it has told its versions."""
    main = next((m for m in info.get("module") or [] if m.get("name") == "ota"), None)
    if main is None:
        return None
    model = str(main.get("product_name") or "") or MODELS.get(serial[:3], "Bambu Lab")
    nozzle = _number(report.get("nozzle_diameter"))
    return Identity(
        name=model,
        model=model,
        serial=serial,
        firmware=str(main.get("sw_ver") or "")[:60] or None,
        nozzles=[nozzle] if nozzle else [],
    )


# --- the connection -------------------------------------------------------------


class Link:
    """An open connection to one printer, and all it has said on it."""

    def __init__(self, address: str, port: int, code: str, pem: str) -> None:
        self.made_with = (address, port, code, pem)
        self.serial = serial_of(pem)
        self._lock = threading.Lock()
        self._report: dict[str, Any] = {}
        self._info: dict[str, Any] = {}
        self._told = threading.Event()  # everything, on this connection
        self._error: str | None = None
        self._asked = 0.0
        self._patience = time.monotonic() + TIMEOUT
        self._client = mqtt.Client(
            CallbackAPIVersion.VERSION2,
            client_id=f"piezario-{uuid.uuid4().hex[:8]}",
            protocol=mqtt.MQTTv311,
        )
        self._client.username_pw_set(USER, code)
        self._client.tls_set_context(only(pem))
        self._client.connect_timeout = TIMEOUT
        self._client.reconnect_delay_set(2, 60)
        self._client.on_connect = self._connected
        self._client.on_connect_fail = self._unreachable
        self._client.on_disconnect = self._gone
        self._client.on_message = self._heard
        self._client.connect_async(address, port, KEEPALIVE)
        self._client.loop_start()

    def close(self) -> None:
        """Hang up."""
        self._client.disconnect()
        self._client.loop_stop()

    def look(self) -> tuple[dict[str, Any], Identity | None]:
        """How it is now, by the last it said on a connection still open."""
        # Waited for once; a printer that is off must not hold up the others.
        if not self._told.wait(max(0.0, self._patience - time.monotonic())):
            raise PrinterError(self._error or "The printer does not answer.")
        if time.monotonic() - self._asked > FULL_EVERY:
            self._ask()
        with self._lock:
            return (
                status_of(self._report),
                identity_of(self.serial, self._report, self._info),
            )

    # What follows runs in the connection's own thread.

    def _ask(self) -> None:
        self._asked = time.monotonic()
        for question in QUESTIONS:
            self._client.publish(f"device/{self.serial}/request", json.dumps(question))

    def _connected(
        self,
        client: mqtt.Client,
        _data: object,
        _flags: object,
        reason: Any,  # noqa: ANN401
        _properties: object,
    ) -> None:
        if reason.is_failure:
            self._error = "The printer refuses the access code."
            return
        self._error = "The printer has not said how it is."
        with self._lock:
            self._report, self._info = {}, {}
        client.subscribe(f"device/{self.serial}/report")
        self._ask()

    def _unreachable(self, _client: mqtt.Client, _data: object) -> None:
        self._told.clear()
        address, port, _code, pem = self.made_with
        try:
            stranger = certificate(address, port) != pem
        except PrinterError as exc:
            self._error = str(exc)
            return
        self._error = (
            "Something else answers at that address, or the printer was reset. "
            "If it is yours, remove it and add it again."
            if stranger
            else "The printer does not answer."
        )

    def _gone(self, *_args: object) -> None:
        self._told.clear()

    def _heard(
        self, _client: mqtt.Client, _data: object, message: mqtt.MQTTMessage
    ) -> None:
        try:
            said = json.loads(message.payload)
        except ValueError:
            return
        if not isinstance(said, dict):
            return
        with self._lock:
            for known, key in ((self._report, "print"), (self._info, "info")):
                news = said.get(key)
                if isinstance(news, dict):
                    merge(known, news)
            if "gcode_state" in self._report:
                self._told.set()


class Links:
    """The connections the bridge keeps, one for each printer."""

    def __init__(self) -> None:
        self._open: dict[uuid.UUID, Link] = {}

    def to(self, key: uuid.UUID, address: str, port: int, code: str, pem: str) -> Link:
        """The printer's connection, made anew if anything about it changed."""
        link = self._open.get(key)
        if link is None or link.made_with != (address, port, code, pem):
            if link is not None:
                link.close()
            link = self._open[key] = Link(address, port, code, pem)
        return link

    def keep(self, keys: set[uuid.UUID]) -> None:
        """Hang up on every other printer."""
        for key in self._open.keys() - keys:
            self._open.pop(key).close()
