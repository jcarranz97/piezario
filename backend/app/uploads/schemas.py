"""Upload request and response bodies."""

import uuid
from typing import Any

from pydantic import BaseModel, Field

from app.uploads.models import UploadStatus


class UploadCreate(BaseModel):
    """Announce a file before sending it."""

    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(ge=0)
    # Folder inside the project; "" (the default) is its root.
    target_dir: str = Field(default="", max_length=500)


class UploadOut(BaseModel):
    """Where an upload stands. Send the next chunk from ``received_bytes``."""

    id: uuid.UUID
    project_id: uuid.UUID
    filename: str
    target_dir: str
    size_bytes: int
    received_bytes: int
    status: UploadStatus
    error_code: str | None
    error: str | None
    result: dict[str, Any]
    # The chunk size the client should use.
    chunk_bytes: int
