"""Standing the parts of a 3MF on the bed.

A part drawn around its own centre is saved half under the bed. The
desktop slicers drop it onto the bed; their command lines do not: one
crashes and the other prints the half that shows. So every item of the
build that reaches below the bed is raised until it stands on it.

A model can be hundreds of megabytes of XML and the worker has less
memory than that, so it is only ever read a piece at a time.
"""

import re
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

MODEL = "3D/3dmodel.model"
MODEL_SETTINGS = "Metadata/model_settings.config"
SUNK = -0.001  # mm; what the slicers themselves call below the bed
MAX_DEPTH = 8
PIECE = 4 * 1024 * 1024

# What a model is made of, apart from its meshes.
_TAG = re.compile(rb"<(object|component|item)\s([^>]*)>")
_ITEM = re.compile(rb"<item\s([^>]*)>")
_ATTR = re.compile(rb'([\w:]+)\s*=\s*"([^"]*)"')
_VERTEX = re.compile(rb"<vertex\s([^>]*)>")
_Z = re.compile(rb'<vertex\s[^>]*?\bz="([^"]+)"')
_PART = re.compile(rb"<part\s([^>]*)>", re.DOTALL)

Affine = tuple[float, ...]
IDENTITY: Affine = (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)
# An object of one of the model files, placed.
Placed = tuple[str, bytes, Affine]


@dataclass
class _Object:
    # The lowest and highest z of its own mesh, if it has one.
    low: float = float("inf")
    high: float = float("-inf")
    components: list[Placed] = field(default_factory=list[Placed])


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


def _whole_tags(pieces: Iterable[bytes]) -> Iterator[bytes]:
    """The same bytes, never cut in the middle of a tag."""
    rest = b""
    for piece in pieces:
        text = rest + piece
        cut = text.rfind(b"<")
        if cut < text.rfind(b">"):
            cut = len(text)
        rest = text[cut:]
        yield text[:cut]
    yield rest


def _pieces(z: zipfile.ZipFile, path: str) -> Iterator[bytes]:
    with z.open(path) as handle:
        while piece := handle.read(PIECE):
            yield piece


class _Files:
    """The model files of a 3MF, read as they are needed."""

    def __init__(self, z: zipfile.ZipFile) -> None:
        self._zip = z
        self._objects: dict[str, dict[bytes, _Object]] = {}
        self.items: list[tuple[bytes, Affine]] = []
        settings = z.read(MODEL_SETTINGS) if MODEL_SETTINGS in z.namelist() else b""
        # Modifiers and cut-outs may well hang below the bed.
        self._unprinted = {
            a.get(b"id", b"")
            for a in map(_attrs, _PART.findall(settings))
            if a.get(b"subtype", b"normal_part") != b"normal_part"
        }

    def _meshes(
        self, path: str
    ) -> Iterator[tuple[bytes, bytes, re.Match[bytes] | None]]:
        """Each stretch of XML with the object it is in and the tag ending it."""
        current = b""
        for text in _whole_tags(_pieces(self._zip, path)):
            at = 0
            for tag in _TAG.finditer(text):
                yield current, text[at : tag.start()], tag
                at = tag.end()
                if tag[1] == b"object":
                    current = _attrs(tag[2]).get(b"id", b"")
            yield current, text[at:], None

    def objects(self, path: str) -> dict[bytes, _Object]:
        """What a model file defines; the main one's build items too."""
        if path in self._objects:
            return self._objects[path]
        out: dict[bytes, _Object] = {}
        self._objects[path] = out
        if path not in self._zip.namelist():
            return out
        for oid, xml, tag in self._meshes(path):
            if zs := [float(v) for v in _Z.findall(xml)]:
                o = out.setdefault(oid, _Object())
                o.low, o.high = min(o.low, *zs), max(o.high, *zs)
            if tag is None or tag[1] == b"object":
                continue
            a = _attrs(tag[2])
            target, m = a.get(b"objectid", b""), _affine(a.get(b"transform"))
            if tag[1] == b"component":
                sub = a.get(b"path", path.encode()).decode().lstrip("/")
                out.setdefault(oid, _Object()).components.append((sub, target, m))
            elif path == MODEL:
                self.items.append((target, m))
        return out

    def meshes_of(self, placed: Placed, depth: int = 0) -> list[Placed]:
        """The meshes an object comes down to, each where it ends up."""
        path, oid, m = placed
        o = self.objects(path).get(oid)
        if o is None or depth > MAX_DEPTH or (depth and oid in self._unprinted):
            return []
        out = [placed] if o.low <= o.high else []
        for sub, sub_id, t in o.components:
            out += self.meshes_of((sub, sub_id, _compose(t, m)), depth + 1)
        return out

    def lows(self, wanted: set[Placed]) -> dict[Placed, float]:
        """The lowest each placed mesh reaches."""
        out: dict[Placed, float] = {}
        tilted: dict[str, dict[bytes, list[Placed]]] = {}
        for p in wanted:
            path, oid, m = p
            if m[2] == 0 and m[5] == 0:  # its own height is enough
                o = self.objects(path)[oid]
                out[p] = min(z * m[8] + m[11] for z in (o.low, o.high))
            else:
                tilted.setdefault(path, {}).setdefault(oid, []).append(p)
                out[p] = float("inf")
        for path, by_object in tilted.items():
            for oid, xml, _tag in self._meshes(path):
                if oid not in by_object:
                    continue
                for vertex in _VERTEX.findall(xml):
                    a = _attrs(vertex)
                    x, y, z = (float(a.get(k, b"0")) for k in (b"x", b"y", b"z"))
                    for p in by_object[oid]:
                        m = p[2]
                        low = x * m[2] + y * m[5] + z * m[8] + m[11]
                        out[p] = min(out[p], low)
        return out


def lifts(z: zipfile.ZipFile) -> list[float] | None:
    """How far each item of the build has to be raised, in order.

    None when they all stand on the bed already.
    """
    if MODEL not in z.namelist():
        return None
    files = _Files(z)
    files.objects(MODEL)
    parts = [files.meshes_of((MODEL, oid, m)) for oid, m in files.items]
    lows = files.lows({p for placed in parts for p in placed})
    out = [
        -low if (low := min((lows[p] for p in placed), default=0.0)) < SUNK else 0.0
        for placed in parts
    ]
    return out if any(out) else None


def raised(pieces: Iterable[bytes], by: list[float]) -> Iterator[bytes]:
    """A main model's XML with its items raised by ``lifts``."""
    left = iter(by)

    def raise_item(item: re.Match[bytes]) -> bytes:
        lift = next(left, 0.0)
        if not lift:
            return item[0]
        a = _attrs(item[1])
        m = _affine(a.get(b"transform"))
        moved = " ".join(f"{v:.9g}" for v in (*m[:11], m[11] + lift)).encode()
        if b"transform" in a:
            return re.sub(
                rb'(\btransform\s*=\s*")[^"]*', lambda t: t[1] + moved, item[0]
            )
        return item[0].replace(b"<item ", b'<item transform="' + moved + b'" ', 1)

    for text in _whole_tags(pieces):
        yield _ITEM.sub(raise_item, text)
