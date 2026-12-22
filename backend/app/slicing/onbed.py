"""Standing the parts of a 3MF on the bed.

A part drawn around its own centre is saved half under the bed. The
desktop slicers drop it onto the bed; their command lines do not: one
crashes and the other prints the half that shows. So every item of the
build that reaches below the bed is raised until it stands on it.
"""

import re
import zipfile
from dataclasses import dataclass, field

MODEL = "3D/3dmodel.model"
MODEL_SETTINGS = "Metadata/model_settings.config"
MAX_BYTES = 300 * 1024 * 1024  # of XML; more than that is left as it is
SUNK = -0.001  # mm; what the slicers themselves call below the bed
MAX_DEPTH = 8

_OBJECT = re.compile(rb"<object\s([^>]*)>(.*?)</object>", re.DOTALL)
_COMPONENT = re.compile(rb"<component\s([^>]*)>")
_ITEM = re.compile(rb"<item\s([^>]*)>")
_ATTR = re.compile(rb'([\w:]+)\s*=\s*"([^"]*)"')
_VERTEX = re.compile(rb"<vertex\s([^>]*)>")
_Z = re.compile(rb'<vertex\s[^>]*?\bz="([^"]+)"')
_PART = re.compile(rb"<part\s([^>]*)>", re.DOTALL)

Affine = tuple[float, ...]
IDENTITY: Affine = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)


@dataclass
class _Object:
    vertices: bytes  # the XML they are in
    extent: tuple[float, float] | None  # lowest and highest z
    components: list[tuple[str, bytes, Affine]] = field(
        default_factory=list[tuple[str, bytes, Affine]]
    )


def _attrs(tag: bytes) -> dict[bytes, bytes]:
    return {k.rpartition(b":")[2]: v for k, v in _ATTR.findall(tag)}


def _affine(value: bytes | None) -> Affine:
    parts = tuple(float(x) for x in (value or b"").split())
    return parts if len(parts) == len(IDENTITY) else IDENTITY


def _compose(a: Affine, b: Affine) -> Affine:
    """``a`` then ``b``: a point goes through ``a`` first."""
    return tuple(
        sum(a[r * 3 + k] * b[k * 3 + c] for k in range(3)) + (b[9 + c] if r == 3 else 0)  # noqa: PLR2004
        for r in range(4)
        for c in range(3)
    )


def _read(xml: bytes, path: str) -> dict[bytes, _Object]:
    out: dict[bytes, _Object] = {}
    for m in _OBJECT.finditer(xml):
        body = m[2]
        zs = [float(z) for z in _Z.findall(body)]
        out[_attrs(m[1]).get(b"id", b"")] = _Object(
            body if zs else b"",
            (min(zs), max(zs)) if zs else None,
            [
                (
                    a.get(b"path", path.encode()).decode().lstrip("/"),
                    a.get(b"objectid", b""),
                    _affine(a.get(b"transform")),
                )
                for a in map(_attrs, _COMPONENT.findall(body))
            ],
        )
    return out


def _lowest(o: _Object, m: Affine) -> float | None:
    """The lowest a mesh reaches once placed."""
    if o.extent is None:
        return None
    if m[2] == 0 and m[5] == 0:  # not tilted: its own height is enough
        return min(z * m[8] + m[11] for z in o.extent)
    low = float("inf")
    for tag in _VERTEX.findall(o.vertices):
        a = _attrs(tag)
        x, y, z = (float(a.get(k, b"0")) for k in (b"x", b"y", b"z"))
        low = min(low, x * m[2] + y * m[5] + z * m[8] + m[11])
    return low


class _Files:
    """The model files of a 3MF, read as they are needed."""

    def __init__(self, z: zipfile.ZipFile) -> None:
        self._zip = z
        self._read: dict[str, dict[bytes, _Object]] = {}
        settings = z.read(MODEL_SETTINGS) if MODEL_SETTINGS in z.namelist() else b""
        # Modifiers and cut-outs may well hang below the bed.
        self._unprinted = {
            a.get(b"id", b"")
            for a in map(_attrs, _PART.findall(settings))
            if a.get(b"subtype", b"normal_part") != b"normal_part"
        }

    def lowest(self, path: str, oid: bytes, m: Affine, depth: int = 0) -> float | None:
        """The lowest an object reaches, with all it is made of."""
        if path not in self._read:
            known = path in self._zip.namelist()
            self._read[path] = _read(self._zip.read(path), path) if known else {}
        o = self._read[path].get(oid)
        if o is None or depth > MAX_DEPTH or (depth and oid in self._unprinted):
            return None
        found = [_lowest(o, m)]
        for sub, sub_id, t in o.components:
            found.append(self.lowest(sub, sub_id, _compose(t, m), depth + 1))
        return min((f for f in found if f is not None), default=None)


def raised(z: zipfile.ZipFile) -> tuple[bytes, float] | None:
    """The main model with its sunken items raised, and by how much at most.

    None when they all stand on the bed already.
    """
    models = [i for i in z.infolist() if i.filename.endswith(".model")]
    if MODEL not in z.namelist() or sum(i.file_size for i in models) > MAX_BYTES:
        return None
    files = _Files(z)
    xml = z.read(MODEL)
    most = 0.0

    def raise_item(item: re.Match[bytes]) -> bytes:
        nonlocal most
        a = _attrs(item[1])
        m = _affine(a.get(b"transform"))
        low = files.lowest(MODEL, a.get(b"objectid", b""), m)
        if low is None or low >= SUNK:
            return item[0]
        most = max(most, -low)
        moved = " ".join(f"{v:.9g}" for v in (*m[:11], m[11] - low)).encode()
        if b"transform" in a:
            return re.sub(
                rb'(\btransform\s*=\s*")[^"]*', lambda t: t[1] + moved, item[0]
            )
        return item[0].replace(b"<item ", b'<item transform="' + moved + b'" ', 1)

    out = _ITEM.sub(raise_item, xml)
    return (out, most) if most else None
