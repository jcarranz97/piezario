"""Tokens as the API speaks of them."""

import datetime as dt
import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints


class TokenIn(BaseModel):
    """A token to make."""

    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ]
    channel: Literal["cli", "mcp"] = "cli"


class TokenOut(BaseModel):
    """A token, without the token."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    prefix: str
    channel: str
    last_used_at: dt.datetime | None
    created_at: dt.datetime


class TokenMade(TokenOut):
    """The one time it is shown whole."""

    token: str
    # Where pz signs in, when the server knows its own address.
    api_url: str | None = None
