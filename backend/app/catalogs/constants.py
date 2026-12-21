"""Slugs a catalog may not take.

A catalog lives at ``/{slug}``, a root-level segment, so any top-level
route of the frontend, and a few kept for later, are reserved.
"""

import re

SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,78}[a-z0-9])?$")

RESERVED_SLUGS = frozenset(
    {
        "admin",
        "api",
        "assets",
        "catalogs",
        "favicon.ico",
        "health",
        "help",
        "login",
        "logout",
        "media",
        "new",
        "robots.txt",
        "settings",
        "static",
        "_next",
    }
)
