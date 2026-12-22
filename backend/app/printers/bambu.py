"""Speaking to a Bambu Lab printer over the local network (IR-007).

It talks over MQTT, on a connection that stays open: a P1 or an A1 tells
everything once when asked, then only what changes. Files go over FTPS and
its camera has a port of its own. Bambu's cloud is never used.

Watching takes two questions and changes nothing. All it can be told is
at the end: print a file, pause, resume and cancel. There is no way here to
send it G-code, a temperature or a move (FR-314). It only obeys in LAN
mode with Developer mode on.

Its certificate is its own maker's, not one a system trusts, but it names
the printer's serial. The first one seen is kept, and the access code is
sent to nobody who cannot show that same one.
"""

import contextlib
import ftplib
import itertools
import json
import logging
import re
import socket
import ssl
import struct
import threading
import time
import uuid
import zipfile
from typing import Any, BinaryIO

import paho.mqtt.client as mqtt
from cryptography import x509
from cryptography.x509.oid import NameOID
from paho.mqtt.enums import CallbackAPIVersion

from app.printers.common import Identity, PrinterError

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
FILES_PORT = 990
FILES_TIMEOUT = 30.0
CAMERA_PORT = 6000
LARGEST = 4 * 1024 * 1024  # of a picture
ANSWER = 10.0  # seconds for it to say what it makes of a command
REST = 3.0  # seconds; told to print a file just written, a P1 may not
COMMANDS = {"pause": "pause", "resume": "resume", "cancel": "stop"}
_SAFE_NAME = re.compile(r"[A-Za-z0-9._-]{1,120}\.gcode\.3mf")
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
        self._numbers = itertools.count(1000)
        self._answers: dict[str, dict[str, Any]] = {}
        self._answered = threading.Condition(self._lock)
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

    def raw(self) -> dict[str, Any]:
        """Its own words for how it is, few of them looked at."""
        with self._lock:
            keys = ("subtask_name", "gcode_state", "print_error")
            return {k: self._report.get(k) for k in keys}

    def tell(self, command: str, **said: object) -> None:
        """Have it do something. Raises if it says no; silence is not a no."""
        if not self._told.is_set():
            msg = "The printer does not answer."
            raise PrinterError(msg)
        number = str(next(self._numbers))
        order = {"print": {"sequence_id": number, "command": command, **said}}
        self._client.publish(f"device/{self.serial}/request", json.dumps(order))
        with self._answered:
            self._answered.wait_for(lambda: number in self._answers, ANSWER)
            answer = self._answers.pop(number, None)
        if answer is None:
            logger.warning("%s: nothing said of %s", self.serial[-4:], command)
            return
        if str(answer.get("result", "success")).lower() != "success":
            why = str(answer.get("reason") or "it did not say why")[:300]
            if "verify" in why.lower():
                why = "turn on Developer mode, in its network settings"
            msg = f"The printer refused: {why}."
            raise PrinterError(msg)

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
                if not isinstance(news, dict):
                    continue
                if key == "print" and news.get("command") != "push_status":
                    # An answer repeats what was asked, which is not how it is.
                    if "result" in news:
                        self._answers[str(news.get("sequence_id"))] = news
                        self._answered.notify_all()
                    continue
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

    def of(self, key: uuid.UUID) -> Link | None:
        """The printer's connection, if there is one."""
        return self._open.get(key)

    def keep(self, keys: set[uuid.UUID]) -> None:
        """Hang up on every other printer."""
        for key in self._open.keys() - keys:
            self._open.pop(key).close()


# --- its camera -----------------------------------------------------------------


def _exactly(sock: ssl.SSLSocket, size: int) -> bytes:
    out = bytearray()
    while len(out) < size:
        part = sock.recv(min(65536, size - len(out)))
        if not part:
            msg = "The printer's camera does not answer."
            raise PrinterError(msg)
        out += part
    return bytes(out)


def picture(address: str, code: str, pem: str) -> bytes | None:
    """What a P1 or an A1 sees now; it sends pictures one after another."""
    hello = struct.pack("<IIII", 0x40, 0x3000, 0, 0)
    hello += USER.encode().ljust(32, b"\0") + code.encode()[:32].ljust(32, b"\0")
    try:
        with (
            socket.create_connection((address, CAMERA_PORT), TIMEOUT) as plain,
            only(pem).wrap_socket(plain) as sock,
        ):
            sock.sendall(hello)
            size = int.from_bytes(_exactly(sock, 16)[:4], "little")
            if not 0 < size <= LARGEST:
                return None
            image = _exactly(sock, size)
    except OSError as exc:
        msg = "The printer's camera does not answer."
        raise PrinterError(msg) from exc
    whole = image.startswith(b"\xff\xd8") and image.rstrip(b"\0").endswith(b"\xff\xd9")
    return image if whole else None


# --- what it can be told to do --------------------------------------------------


class _Files(ftplib.FTP_TLS):
    """FTP under TLS from the first byte, which the library does not do."""

    _plain_or_not: socket.socket | None = None

    @property
    def sock(self) -> socket.socket | None:
        return self._plain_or_not

    @sock.setter
    def sock(self, value: socket.socket | None) -> None:  # pyright: ignore[reportIncompatibleVariableOverride]
        if value is not None and not isinstance(value, ssl.SSLSocket):
            value = self.context.wrap_socket(value)
        self._plain_or_not = value


def filaments_in(source: BinaryIO) -> int:
    """How many filaments a sliced file declares, used by the plate or not."""
    try:
        with zipfile.ZipFile(source) as z:
            made = json.loads(z.read("Metadata/project_settings.config"))
            return len(made["filament_colour"])
    except (KeyError, TypeError, ValueError, zipfile.BadZipFile):
        return 0
    finally:
        source.seek(0)


def put(address: str, code: str, pem: str, source: BinaryIO, filename: str) -> None:
    """Write a file to its card, and check that all of it is there."""
    size = source.seek(0, 2)
    source.seek(0)
    try:
        with _Files(context=only(pem)) as ftp:
            ftp.connect(address, FILES_PORT, FILES_TIMEOUT)
            ftp.login(USER, code)
            ftp.prot_p()
            ftp.voidcmd("TYPE I")
            data = ftp.transfercmd(f"STOR {filename}")
            try:
                while block := source.read(256 * 1024):
                    data.sendall(block)
                # It never answers a goodbye, so none is waited for.
                with contextlib.suppress(OSError):
                    data.shutdown(socket.SHUT_WR)
            finally:
                data.close()
            ftp.voidresp()
            there = ftp.size(filename)
    except (*ftplib.all_errors, EOFError) as exc:
        logger.warning("sending %s: %r", filename, exc)
        msg = "The file could not be written to the printer. Has it a card in?"
        raise PrinterError(msg) from exc
    if there != size:
        msg = "The file did not arrive whole."
        raise PrinterError(msg)


def mapping(tools: dict[int, int], filaments: int) -> list[int]:
    """The slot for each filament of the file, both from 0; -1 for one unused."""
    return [tools.get(n, 0) - 1 for n in range(1, max(filaments, *tools, 1) + 1)]


class Voice:
    """A Bambu Lab, as the bridge speaks to every printer."""

    def __init__(self, link: Link) -> None:
        self._link = link
        self._filaments = 0

    def status(self) -> dict[str, Any]:
        """How it is now."""
        return self._link.look()[0]

    def upload(self, source: BinaryIO, filename: str, sha256: str) -> None:
        """Put a file among its own."""
        del sha256  # it has no way to check one
        self._filaments = filaments_in(source)
        address, _port, code, pem = self._link.made_with
        put(address, code, pem, source, filename)
        time.sleep(REST)

    def start(
        self, filename: str, plate: int, tools: dict[int, int], options: dict[str, Any]
    ) -> None:
        """Print a plate of an uploaded file, each filament from its slot."""
        if not _SAFE_NAME.fullmatch(filename):
            msg = "That file name cannot be printed."
            raise PrinterError(msg)
        self._link.tell(
            "project_file",
            param=f"Metadata/plate_{int(plate)}.gcode",
            url=f"ftp:///{filename}",
            file="",
            md5="",
            # By which it is told apart from everybody else's.
            subtask_name=filename,
            project_id="0",
            profile_id="0",
            task_id="0",
            subtask_id="0",
            bed_type="auto",
            bed_levelling=bool(options.get("bed_level", False)),
            flow_cali=bool(options.get("flow_calibrate", False)),
            timelapse=bool(options.get("timelapse", False)),
            vibration_cali=False,
            layer_inspect=False,
            use_ams=True,
            ams_mapping=mapping(tools, self._filaments),
        )

    def command(self, what: str) -> None:
        """Pause, resume or cancel."""
        self._link.tell(COMMANDS[what], param="")

    def ending(self, filename: str, *, seen: bool) -> tuple[str, int | None] | None:
        """How it ended, while it still says so; it keeps no history."""
        raw = self._link.raw()
        if not seen or raw["subtask_name"] != filename:
            return None  # what it says may be of the print before
        if raw["gcode_state"] != "FAILED":
            return None
        fault = _whole(raw["print_error"])
        return ("error" if fault not in {0, CANCELLED} else "cancelled"), None
