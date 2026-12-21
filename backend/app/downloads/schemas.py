"""Download link responses."""

import datetime as dt

from pydantic import BaseModel


class DownloadLink(BaseModel):
    """A signed link. Absolute when ``PUBLIC_API_URL`` is set."""

    url: str
    expires_at: dt.datetime
    filename: str
    size_bytes: int
