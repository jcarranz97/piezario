"""Reading a Klipper printer through Moonraker (IR-008).

Only what is asked for here is ever sent, and all of it is a ``GET``:
nothing in this module can move, heat, start or stop a printer.
"""

from dataclasses import dataclass
from typing import Any

import httpx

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


class PrinterError(Exception):
    """The printer did not answer, or not as Moonraker does."""


@dataclass(frozen=True)
class Identity:
    """What a printer says it is."""

    name: str
    model: str
    serial: str | None
    firmware: str | None
    nozzles: list[float]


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
