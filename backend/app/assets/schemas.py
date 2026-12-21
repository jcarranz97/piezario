"""Fonts and icons as the browser sees them."""

import uuid

from pydantic import BaseModel, Field

from app.assets.models import AssetTree
from app.projects.models import FileOrigin


class LicenseRef(BaseModel):
    """A LICENSE file beside a font or icon."""

    asset_id: uuid.UUID
    label: str | None


class AssetOut(BaseModel):
    """One stored file of either tree."""

    id: uuid.UUID
    tree: AssetTree
    rel_path: str
    name: str
    size_bytes: int
    content_hash: str
    origin: FileOrigin


class FontOut(AssetOut):
    """A font, with what its name says about it (FR-104)."""

    family: str
    style: str
    format: str
    css_id: str
    categories: list[str]
    license: LicenseRef | None


class IconOut(AssetOut):
    """An icon."""

    title: str
    categories: list[str]
    license: LicenseRef | None


class IconFolder(BaseModel):
    """A folder of the icons tree, with its README's description (FR-108)."""

    path: str
    description: str | None = None
    tags: list[str] = Field(default_factory=list[str])
    source: str | None = None
    license: str | None = None
    body: str = ""
    readme: AssetOut | None = None
    license_file: AssetOut | None = None


class FontList(BaseModel):
    """The Fonts tab."""

    fonts: list[FontOut]
    # LICENSE files, so a server-added one can be removed.
    licenses: list[AssetOut]


class IconList(BaseModel):
    """The Icons tab."""

    icons: list[IconOut]
    folders: list[IconFolder]


class AssetAdded(BaseModel):
    """What adding a file did."""

    asset: AssetOut
    # created | replaced | unchanged
    outcome: str


class IconImport(BaseModel):
    """Save an icon from the online library (FR-109)."""

    url: str = Field(max_length=1000)
    folder: str = Field(default="", max_length=500)


class OnlineIcon(BaseModel):
    """One search result."""

    id: str
    title: str
    url: str


class IconSearch(BaseModel):
    """A page of online search results."""

    term: str
    count: int
    start: int
    icons: list[OnlineIcon]
    next_start: int | None
