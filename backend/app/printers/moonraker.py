"""Reading a Klipper printer through Moonraker (IR-008).

The first half only reads. The second is everything a printer can be told
to do: take a file, print it, pause, resume and cancel. There is no way
here to send it a line of G-code, a temperature or a move (FR-314).
"""

import json
import re
import time
from email.utils import parsedate_to_datetime
from typing import Any, BinaryIO
from urllib.parse import quote

import httpx
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect as websocket

from app.printers.common import Identity, PrinterError

PORT = 7125
TIMEOUT = 4.0
TOOLHEADS = 8  # more than any printer it speaks to has
OBJECTS = (
    "webhooks",
    "print_stats",
    "virtual_sdcard",
    "display_status",
    "heater_bed",
    "toolhead",
    # The Snapmaker U1's word on what is loaded in each toolhead.
    "print_task_config",
    *("extruder" if n == 0 else f"extruder{n}" for n in range(TOOLHEADS)),
)
STATES = {
    "standby": "idle",
    "printing": "printing",
    "paused": "paused",
    "complete": "finished",
    "cancelled": "idle",
    "error": "error",
}


def _get(client: httpx.Client, path: str, **params: str) -> dict[str, Any]:
    try:
        r = client.get(path, params=params)
    except httpx.HTTPError as exc:
        msg = "The printer does not answer."
        raise PrinterError(msg) from exc
    if r.status_code in {401, 403}:
        msg = "The printer asks for an API key, or the one given is wrong."
        raise PrinterError(msg)
    try:
        result = r.json()["result"]
    except (ValueError, KeyError, TypeError) as exc:
        msg = f"The printer gave an unexpected answer ({r.status_code})."
        raise PrinterError(msg) from exc
    if not isinstance(result, dict):
        msg = "The printer gave an unexpected answer."
        raise PrinterError(msg)
    return result


def connect(
    address: str,
    port: int = PORT,
    api_key: str | None = None,
    timeout: float = TIMEOUT,
) -> httpx.Client:
    """A client for one printer. The caller closes it."""
    return httpx.Client(
        base_url=f"http://{address}:{port}",
        headers={"X-Api-Key": api_key} if api_key else {},
        timeout=timeout,
        follow_redirects=False,
    )


def identify(client: httpx.Client) -> Identity:
    """The printer's model, serial, firmware and nozzles."""
    info = _get(client, "/machine/system_info").get("system_info") or {}
    product = info.get("product_info") or {}
    host = _get(client, "/printer/info")
    nozzles = [
        t["nozzle"] for t in _toolheads(_objects(client)) if t["nozzle"] is not None
    ]
    model = str(product.get("machine_type") or "Klipper")
    return Identity(
        name=str(product.get("device_name") or host.get("hostname") or model),
        model=model,
        serial=str(product["serial_number"]) if product.get("serial_number") else None,
        firmware=str(product.get("firmware_version") or "")[:60] or None,
        nozzles=nozzles,
    )


def _objects(client: httpx.Client) -> dict[str, Any]:
    status = _get(client, "/printer/objects/query", **dict.fromkeys(OBJECTS, "")).get(
        "status"
    )
    return status if isinstance(status, dict) else {}


def _number(value: object) -> float | None:
    return float(value) if isinstance(value, int | float) else None


def _at(values: object, index: int) -> object:
    return values[index] if isinstance(values, list) and index < len(values) else None


def _toolheads(objects: dict[str, Any]) -> list[dict[str, Any]]:
    loaded = objects.get("print_task_config") or {}
    active = (objects.get("toolhead") or {}).get("extruder")
    out: list[dict[str, Any]] = []
    for n in range(TOOLHEADS):
        key = "extruder" if n == 0 else f"extruder{n}"
        extruder = objects.get(key)
        if not extruder:
            continue
        filament = None
        if _at(loaded.get("filament_exist"), n):
            kind = str(_at(loaded.get("filament_type"), n) or "")
            colour = str(_at(loaded.get("filament_color_rgba"), n) or "")
            filament = {
                "type": kind if kind and kind != "NONE" else None,
                "color": f"#{colour[:6].upper()}" if len(colour) >= 6 else None,  # noqa: PLR2004
            }
        out.append(
            {
                "tool": n + 1,
                "nozzle": _number(extruder.get("nozzle_diameter")),
                "temperature": _number(extruder.get("temperature")),
                "target": _number(extruder.get("target")),
                "active": key == active,
                "filament": filament,
            }
        )
    return out


def estimated_seconds(client: httpx.Client, filename: str) -> int | None:
    """How long the slicer said a file would take."""
    try:
        meta = _get(client, "/server/files/metadata", filename=filename)
    except PrinterError:
        return None  # a file without any is still being printed
    seconds = _number(meta.get("estimated_time"))
    return int(seconds) if seconds else None


PICTURE_WIDE = 320
PNG = b"\x89PNG\r\n\x1a\n"


def thumbnail(client: httpx.Client, filename: str, most: int) -> bytes | None:
    """The picture a slicer left in a file, up to ``most`` bytes; None without."""
    try:
        listed = _get(client, "/server/files/metadata", filename=filename)
    except PrinterError:
        return None
    fits = [
        t
        for t in listed.get("thumbnails") or []
        if isinstance(t, dict)
        and (_number(t.get("width")) or 0) <= PICTURE_WIDE
        and (_number(t.get("size")) or 0) <= most
    ]
    if not fits:
        return None
    best = max(fits, key=lambda t: _number(t.get("width")) or 0)
    # Beside the file it is of.
    path = [*filename.split("/")[:-1], *str(best.get("relative_path")).split("/")]
    if ".." in path:
        return None
    try:
        r = client.get(f"/server/files/gcodes/{quote('/'.join(path))}")
    except httpx.HTTPError:
        return None
    good = r.is_success and r.content.startswith(PNG) and len(r.content) <= most
    return r.content if good else None


def read_status(client: httpx.Client) -> dict[str, Any]:
    """The printer's state, as the Printers tab shows it."""
    o = _objects(client)
    hooks = o.get("webhooks") or {}
    stats = o.get("print_stats") or {}
    layers = stats.get("info") or {}
    bed = o.get("heater_bed") or {}
    state = STATES.get(str(stats.get("state")), "idle")
    error = str(stats.get("message") or "") or None
    if hooks.get("state") not in {None, "ready"}:
        state, error = "error", str(hooks.get("state_message") or "Not ready.")
    # What the slicer wrote into the file knows about time; how far into
    # the file it is only knows about bytes.
    said = _number((o.get("display_status") or {}).get("progress"))
    read = _number((o.get("virtual_sdcard") or {}).get("progress"))
    return {
        "state": state,
        "error": error if state == "error" else None,
        "job": str(stats.get("filename") or "") or None,
        "progress": said or read,
        "elapsed": _number(stats.get("print_duration")),
        "layer": layers.get("current_layer"),
        "layers": layers.get("total_layer"),
        "bed": {
            "temperature": _number(bed.get("temperature")),
            "target": _number(bed.get("target")),
        },
        "toolheads": _toolheads(o),
    }


# --- its camera ------------------------------------------------------------------

STALE = 5.0  # seconds; an older picture is from before the camera woke
LARGEST = 4 * 1024 * 1024


def wake_camera(address: str, port: int, api_key: str | None) -> None:
    """Have a Snapmaker U1 write what its camera sees, for some minutes.

    It has no stream: once asked, as its own app does, it rewrites one
    picture several times a second. It takes this over a WebSocket only.
    """
    ask = {
        "jsonrpc": "2.0",
        "method": "camera.start_monitor",
        "params": {"domain": "lan", "interval": 0, "req_id": 1},
        "id": 1,
    }
    try:
        with websocket(
            f"ws://{address}:{port}/websocket",
            additional_headers={"X-Api-Key": api_key} if api_key else None,
            open_timeout=TIMEOUT,
            close_timeout=1,
            proxy=None,
        ) as ws:
            ws.send(json.dumps(ask))
            until = time.monotonic() + TIMEOUT
            while (left := until - time.monotonic()) > 0:
                said = json.loads(ws.recv(timeout=left))
                if said.get("id") != 1:
                    continue  # it tells everybody everything
                if "error" in said:
                    msg = "The printer has no camera to look through."
                    raise PrinterError(msg)
                return
    except TimeoutError:
        return  # some firmware does not answer; the picture will tell
    except (OSError, WebSocketException, ValueError) as exc:
        msg = "The printer's camera does not answer."
        raise PrinterError(msg) from exc


def picture(client: httpx.Client) -> bytes | None:
    """What the camera sees now; None if it is not awake yet or mid-write."""
    try:
        r = client.get("/server/files/camera/monitor.jpg")
    except httpx.HTTPError as exc:
        msg = "The printer does not answer."
        raise PrinterError(msg) from exc
    if r.status_code != httpx.codes.OK or len(r.content) > LARGEST:
        return None
    try:
        # Both by the printer's own clock, which need not be right.
        now, taken = (
            parsedate_to_datetime(r.headers[h]) for h in ("date", "last-modified")
        )
    except (KeyError, ValueError):
        return None
    whole = r.content.startswith(b"\xff\xd8") and r.content.rstrip(
        b"\x00\r\n"
    ).endswith(b"\xff\xd9")
    if not whole or (now - taken).total_seconds() > STALE:
        return None
    return r.content


# --- what a printer can be told to do -------------------------------------------

UPLOAD_TIMEOUT = 300.0
START_TIMEOUT = 60.0
# What Moonraker's own start hands the printer from the file it has read,
# under the names the Snapmaker U1's firmware takes them by.
METADATA = {
    "line_width": "line_width",
    "layer_height": "layer_height",
    "outer_wall_speed": "outer_wall_speed",
    "nozzle_diameter_list": "nozzle_diameter_list",
    "nozzle_temp": "nozzle_temp",
    "filament_type": "filament_type",
    "filament_flow_ratio": "filament_flow_ratio",
    "filament_diameter": "filament_diameter",
    "filament_max_volumetric_speed": "filament_max_volumetric_speed",
    "filament_used_g": "filament_weight",
    "filament_used_mm": "filament_used_mm",
    "outer_wall_acceleration": "outer_wall_acceleration",
    "filament_volume_type": "filament_volume_type",
    "print_sequence": "print_sequence",
    "outer_wall_speed_list": "outer_wall_speed_list",
    "outer_wall_acceleration_list": "outer_wall_acceleration_list",
    "process_flow_support": "process_flow_support",
    "filament_is_support": "filament_is_support",
    "slicer": "slicer",
    "slicer_version": "slicer_version",
}
_SAFE_NAME = re.compile(r"[A-Za-z0-9._-]{1,120}\.gcode")


def _post(
    client: httpx.Client,
    path: str,
    timeout: float = TIMEOUT,
    **kwargs: Any,  # noqa: ANN401 — httpx's own
) -> None:
    try:
        r = client.post(path, timeout=timeout, **kwargs)
    except httpx.HTTPError as exc:
        msg = "The printer does not answer."
        raise PrinterError(msg) from exc
    if r.is_success:
        return
    try:
        said = str(r.json()["error"]["message"])
    except (ValueError, KeyError, TypeError):
        said = f"error {r.status_code}"
    msg = f"The printer refused: {said[:400]}"
    raise PrinterError(msg)


def upload(client: httpx.Client, source: BinaryIO, filename: str, sha256: str) -> None:
    """Put a file among the printer's own, checked on arrival. Prints nothing."""
    _post(
        client,
        "/server/files/upload",
        UPLOAD_TIMEOUT,
        data={"root": "gcodes", "checksum": sha256, "print": "false"},
        files={"file": (filename, source, "application/octet-stream")},
    )


def start(
    client: httpx.Client, filename: str, tools: dict[int, int], options: dict[str, Any]
) -> None:
    """Print an uploaded file, each slot from the toolhead given for it.

    Moonraker's plain start knows nothing of toolheads, so this is the
    U1's own start command with the same parameters its screen gives.
    Slots and toolheads count from 1 here and from 0 there.
    """
    if not _SAFE_NAME.fullmatch(filename):
        msg = "That file name cannot be printed."
        raise PrinterError(msg)
    meta = _get(client, "/server/files/metadata", filename=filename)
    given: dict[str, Any] = {
        "map_table": [[slot - 1, tool - 1] for slot, tool in sorted(tools.items())],
        "bed_level": int(bool(options.get("bed_level", False))),
        "flow_calibrate": int(bool(options.get("flow_calibrate", False))),
        "time_lapse_camera": int(bool(options.get("timelapse", False))),
    }
    for name, key in METADATA.items():
        value = meta.get(key)
        if name == "filament_type" and value is not None:
            value = [t or "NONE" for t in str(value).split(";")]
        if value is not None:
            given[name] = value
    script = f'SDCARD_PRINT_FILE_WITH_PARAMETERS FILENAME="{filename}"'
    for name, value in given.items():
        text = str(value)
        if any(c in text for c in '"\n\r;'):
            continue  # nothing the start needs is written like that
        script += f' {name.upper()}="{text}"'
    _post(client, "/printer/gcode/script", START_TIMEOUT, json={"script": script})


def command(client: httpx.Client, what: str) -> None:
    """Pause, resume or cancel what is printing."""
    if what not in {"pause", "resume", "cancel"}:
        raise ValueError(what)
    _post(client, f"/printer/print/{what}", START_TIMEOUT)


def ending(client: httpx.Client, filename: str) -> tuple[str, int | None] | None:
    """How the last print of a file ended, and its seconds; None if it has not."""
    jobs = _get(client, "/server/history/list", limit="10", order="desc").get("jobs")
    for job in jobs if isinstance(jobs, list) else []:
        if job.get("filename") != filename:
            continue
        status = str(job.get("status"))
        if status == "in_progress":
            return None
        seconds = _number(job.get("total_duration"))
        return status, int(seconds) if seconds else None
    return None


class Voice:
    """Moonraker, as the bridge speaks to every printer."""

    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def status(self) -> dict[str, Any]:
        """How it is now."""
        return read_status(self._client)

    def upload(self, source: BinaryIO, filename: str, sha256: str) -> None:
        """Put a file among its own."""
        upload(self._client, source, filename, sha256)

    def start(
        self, filename: str, plate: int, tools: dict[int, int], options: dict[str, Any]
    ) -> None:
        """Print an uploaded file, which is of one plate."""
        del plate
        start(self._client, filename, tools, options)

    def command(self, what: str) -> None:
        """Pause, resume or cancel."""
        command(self._client, what)

    def ending(self, filename: str, *, seen: bool) -> tuple[str, int | None] | None:
        """How the print ended, by the printer's own history."""
        del seen
        return ending(self._client, filename)
