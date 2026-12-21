"""Fonts and icons: list, add on the server, remove, serve (FR-103 to FR-112).

A sync writes the repository's files (``app.assets.sync``); everything
here is what members do through the web UI. Files added here carry
``origin = upload`` in either kind of catalog (FR-296).
"""

import re
import uuid
from urllib.parse import unquote, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.assets import derive
from app.assets.exceptions import (
    AssetContentInvalidError,
    AssetExistsError,
    AssetFromRepositoryError,
    AssetNotAllowedError,
    AssetNotFoundError,
    IconSourceError,
)
from app.assets.models import AssetTree, CatalogAsset
from app.assets.schemas import (
    AssetAdded,
    AssetOut,
    FontList,
    FontOut,
    IconFolder,
    IconList,
    IconOut,
    IconSearch,
    LicenseRef,
    OnlineIcon,
)
from app.audit_log import service as audit_log
from app.catalogs.exceptions import CatalogNotFoundError
from app.catalogs.models import Catalog
from app.config import settings
from app.dependencies import CallerInfo
from app.imports.patterns import is_excluded
from app.permissions import require_member
from app.projects.models import FileOrigin
from app.uploads.exceptions import FileTooLargeError, InvalidUploadPathError
from app.uploads.service import clean_dir, clean_filename

ICON_CDN = "cdn.svgapi.com"
SEARCH_PAGE = 20

MEDIA_TYPES = {
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".svg": "image/svg+xml",
    ".md": "text/markdown; charset=utf-8",
}


def media_type(name: str) -> str:
    """What to serve a file as; text for a LICENSE."""
    dot = name.rfind(".")
    return MEDIA_TYPES.get(
        name[dot:].lower() if dot > 0 else "", "text/plain; charset=utf-8"
    )


def _out(a: CatalogAsset) -> AssetOut:
    return AssetOut(
        id=a.id,
        tree=a.tree,
        rel_path=a.rel_path,
        name=a.name,
        size_bytes=a.size_bytes,
        content_hash=a.content_hash,
        origin=a.origin,
    )


def _active(db: Session, catalog_id: uuid.UUID, tree: AssetTree) -> list[CatalogAsset]:
    return list(
        db.scalars(
            select(CatalogAsset)
            .where(
                CatalogAsset.catalog_id == catalog_id,
                CatalogAsset.tree == tree,
                CatalogAsset.active,
            )
            .order_by(CatalogAsset.rel_path)
        )
    )


def _licenses(rows: list[CatalogAsset]) -> dict[str, CatalogAsset]:
    """The LICENSE of each folder, by folder path."""
    out: dict[str, CatalogAsset] = {}
    for a in rows:
        if derive.is_license(a.name):
            out.setdefault(a.folder, a)
    return out


def _license_ref(licenses: dict[str, CatalogAsset], folder: str) -> LicenseRef | None:
    lic = licenses.get(folder)
    if lic is None:
        return None
    return LicenseRef(asset_id=lic.id, label=lic.meta.get("license"))


# --------------------------------------------------------------------------
# Listing.
# --------------------------------------------------------------------------


def list_fonts(db: Session, caller: CallerInfo, catalog_id: uuid.UUID) -> FontList:
    """Every font, its family, style and categories (FR-103 to FR-106)."""
    require_member(db, catalog_id, caller.user)
    rows = _active(db, catalog_id, AssetTree.FONTS)
    licenses = _licenses(rows)
    fonts = [a for a in rows if derive.is_font(a.name)]
    categories = derive.flatten_categories([a.rel_path for a in fonts])
    out: list[FontOut] = []
    for a in fonts:
        family, style = derive.font_name(a.name)
        ext = a.name[a.name.rfind(".") :].lower()
        out.append(
            FontOut(
                **_out(a).model_dump(),
                family=family,
                style=style,
                format=derive.FONT_FORMATS[ext],
                css_id=derive.css_id(a.rel_path),
                categories=categories[a.rel_path],
                license=_license_ref(licenses, a.folder),
            )
        )
    out.sort(key=lambda f: (f.family.lower(), f.style.lower()))
    return FontList(fonts=out, licenses=[_out(a) for a in licenses.values()])


def list_icons(db: Session, caller: CallerInfo, catalog_id: uuid.UUID) -> IconList:
    """Every icon, and each folder with its README (FR-107, FR-108)."""
    require_member(db, catalog_id, caller.user)
    rows = _active(db, catalog_id, AssetTree.ICONS)
    licenses = _licenses(rows)
    folders: dict[str, IconFolder] = {}

    def folder(path: str) -> IconFolder:
        if path not in folders:
            folders[path] = IconFolder(path=path)
        return folders[path]

    icons: list[IconOut] = []
    for a in rows:
        if derive.is_icon(a.name):
            folder(a.folder)
            icons.append(
                IconOut(
                    **_out(a).model_dump(),
                    title=derive.icon_name(a.name),
                    categories=a.folder.split("/") if a.folder else [],
                    license=_license_ref(licenses, a.folder),
                )
            )
        elif derive.is_readme(a.name):
            f = folder(a.folder)
            f.description = a.meta.get("description")
            f.tags = a.meta.get("tags") or []
            f.source = a.meta.get("source")
            f.license = a.meta.get("license")
            f.body = a.meta.get("body") or ""
            f.readme = _out(a)
    for path, lic in licenses.items():
        f = folder(path)
        f.license_file = _out(lic)
        if f.license is None:
            f.license = lic.meta.get("license")
    # Every ancestor is a folder too, so the tree has no gaps.
    for path in list(folders):
        parts = path.split("/") if path else []
        for i in range(len(parts)):
            folder("/".join(parts[:i]))
    return IconList(icons=icons, folders=sorted(folders.values(), key=lambda f: f.path))


# --------------------------------------------------------------------------
# Adding and removing.
# --------------------------------------------------------------------------


def _clean_path(catalog: Catalog, tree: AssetTree, path: str) -> str:
    folder, _, name = path.replace("\\", "/").strip("/").rpartition("/")
    name = clean_filename(name)
    clean = "/".join(p for p in (clean_dir(folder), name) if p)
    parts = clean.split("/")
    for i, seg in enumerate(parts):
        if is_excluded(seg, "/".join(parts[: i + 1]), catalog.exclude):
            raise InvalidUploadPathError(path)
    if not derive.belongs(tree, name):
        raise AssetNotAllowedError(name, tree.value)
    return clean


def _cap(name: str) -> int:
    return (
        settings.MAX_FONT_BYTES
        if derive.is_font(name)
        else settings.MAX_ICON_FILE_BYTES
    )


def store(  # noqa: PLR0913 — every argument is a distinct fact
    db: Session,
    catalog: Catalog,
    tree: AssetTree,
    rel_path: str,
    data: bytes,
    *,
    user_id: uuid.UUID,
    replace: bool,
) -> AssetAdded:
    """Store a file a member added at a clean path. No commit."""
    name = rel_path.rsplit("/", 1)[-1]
    if len(data) > _cap(name):
        raise FileTooLargeError(_cap(name))
    if not derive.looks_right(name, data):
        raise AssetContentInvalidError(name)
    sha, key = storage.save_bytes(data, catalog.id)
    existing = db.scalar(
        select(CatalogAsset).where(
            CatalogAsset.catalog_id == catalog.id,
            CatalogAsset.tree == tree,
            CatalogAsset.rel_path == rel_path,
            CatalogAsset.active,
        )
    )
    if existing is not None and existing.content_hash == sha:
        return AssetAdded(asset=_out(existing), outcome="unchanged")
    if existing is not None and existing.origin is not FileOrigin.UPLOAD:
        raise AssetFromRepositoryError(rel_path)
    if existing is not None and not replace:
        raise AssetExistsError(rel_path)
    row = existing or CatalogAsset(
        catalog_id=catalog.id, tree=tree, rel_path=rel_path, origin=FileOrigin.UPLOAD
    )
    row.size_bytes, row.content_hash, row.storage_key = len(data), sha, key
    row.meta = derive.read_meta(name, data)
    row.uploaded_by_user_id = user_id
    if existing is None:
        db.add(row)
    db.flush()
    return AssetAdded(asset=_out(row), outcome="replaced" if existing else "created")


def add_asset(  # noqa: PLR0913, PLR0917 — the request's parts
    db: Session,
    caller: CallerInfo,
    catalog_id: uuid.UUID,
    tree: AssetTree,
    path: str,
    data: bytes,
    replace: bool,
) -> AssetAdded:
    """Add a font, icon, README or LICENSE on the server (FR-296). Member."""
    catalog, _role = require_member(db, catalog_id, caller.user)
    rel_path = _clean_path(catalog, tree, path)
    added = store(
        db, catalog, tree, rel_path, data, user_id=caller.user.id, replace=replace
    )
    if added.outcome != "unchanged":
        audit_log.record(
            db,
            actor_user_id=caller.user.id,
            channel=caller.channel,
            catalog_id=catalog.id,
            action="ASSET_ADDED",
            target_type="catalog_asset",
            target_id=added.asset.id,
            details={"tree": tree.value, "path": rel_path, "outcome": added.outcome},
        )
    db.commit()
    return added


def _member_asset(db: Session, caller: CallerInfo, asset_id: uuid.UUID) -> CatalogAsset:
    a = db.get(CatalogAsset, asset_id)
    if a is None or not a.active:
        raise AssetNotFoundError
    try:
        require_member(db, a.catalog_id, caller.user)
    except CatalogNotFoundError as exc:
        raise AssetNotFoundError from exc
    return a


def delete_asset(db: Session, caller: CallerInfo, asset_id: uuid.UUID) -> None:
    """Remove a file added on the server. Its blob stays (NFR-018)."""
    a = _member_asset(db, caller, asset_id)
    if a.origin is not FileOrigin.UPLOAD:
        raise AssetFromRepositoryError(a.rel_path)
    a.active = False
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=a.catalog_id,
        action="ASSET_DELETED",
        target_type="catalog_asset",
        target_id=a.id,
        details={"tree": a.tree.value, "path": a.rel_path},
    )
    db.commit()


def open_asset(db: Session, caller: CallerInfo, asset_id: uuid.UUID) -> CatalogAsset:
    """A file to serve, if the caller is a member (FR-112)."""
    return _member_asset(db, caller, asset_id)


# --------------------------------------------------------------------------
# The online icon library (FR-109, FR-110).
# --------------------------------------------------------------------------


def search_icons(term: str, start: int) -> IconSearch:
    """One page of svgapi.com results. The key stays on the server."""
    term = term.strip()
    if not term:
        return IconSearch(term="", count=0, start=0, icons=[], next_start=None)
    try:
        response = httpx.get(
            f"https://api.svgapi.com/v1/{settings.SVGAPI_KEY}/list/",
            params={"search": term, "limit": SEARCH_PAGE, "start": start},
            timeout=8,
        )
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise IconSourceError("Could not reach the online icon library.") from exc
    icons = [
        OnlineIcon(
            id=str(i.get("id", "")),
            title=str(i.get("title") or i.get("slug") or "Icon"),
            url=str(i.get("url", "")),
        )
        for i in data.get("icons") or []
        if _is_cdn(str(i.get("url", "")))
    ]
    return IconSearch(
        term=term,
        count=int(data.get("count") or len(icons)),
        start=start,
        icons=icons,
        next_start=start + SEARCH_PAGE if data.get("next") else None,
    )


def _is_cdn(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme == "https" and parsed.hostname == ICON_CDN


def _slug(url: str) -> str:
    stem = unquote(urlparse(url).path.rsplit("/", 1)[-1])
    stem = re.sub(r"\.svg$", "", stem, flags=re.IGNORECASE)
    return re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-") or "icon"


def import_icon(
    db: Session, caller: CallerInfo, catalog_id: uuid.UUID, url: str, folder: str
) -> AssetAdded:
    """Save an online icon into a folder, never overwriting (FR-110)."""
    catalog, _role = require_member(db, catalog_id, caller.user)
    if not _is_cdn(url):
        raise IconSourceError("That icon is not served from the library's CDN.", 422)
    try:
        response = httpx.get(url, timeout=8, follow_redirects=False)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise IconSourceError("Could not download that icon.") from exc
    data = response.content
    base = _slug(url)
    taken = {a.rel_path for a in _active(db, catalog.id, AssetTree.ICONS)}
    folder_clean = clean_dir(folder)
    prefix = f"{folder_clean}/" if folder_clean else ""
    name, n = f"{base}.svg", 1
    while prefix + name in taken:
        name, n = f"{base}-{n}.svg", n + 1
    rel_path = _clean_path(catalog, AssetTree.ICONS, prefix + name)
    added = store(
        db,
        catalog,
        AssetTree.ICONS,
        rel_path,
        data,
        user_id=caller.user.id,
        replace=False,
    )
    audit_log.record(
        db,
        actor_user_id=caller.user.id,
        channel=caller.channel,
        catalog_id=catalog.id,
        action="ASSET_ADDED",
        target_type="catalog_asset",
        target_id=added.asset.id,
        details={"tree": "icons", "path": rel_path, "outcome": "imported"},
    )
    db.commit()
    return added
