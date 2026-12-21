"""``exclude`` / ``output_dirs`` matching (FR-032).

The same rules as the desktop app's ``matchesPattern`` in
``web/lib/config.ts``, case-insensitively:

* a plain name (``venv``) matches a folder of that name at any depth;
* a ``*`` glob (``*.bak``) matches within one path segment — ``*`` never
  crosses a ``/``;
* a pattern containing ``/`` (``pets/scratch``) matches that one folder,
  by its path relative to the tree root.
"""

import re
from collections.abc import Iterable
from functools import cache


@cache
def _compile(pattern: str) -> re.Pattern[str]:
    escaped = "".join("[^/]*" if ch == "*" else re.escape(ch) for ch in pattern)
    return re.compile(f"^{escaped}$", re.IGNORECASE)


def matches_pattern(name: str, rel_path: str, patterns: Iterable[str]) -> bool:
    """Whether a folder, by name and by root-relative path, matches."""
    return any(
        _compile(p).match(rel_path if "/" in p else name) is not None for p in patterns
    )


def is_excluded(name: str, rel_path: str, patterns: Iterable[str]) -> bool:
    """Dot-prefixed entries are always skipped, plus anything matching."""
    return name.startswith(".") or matches_pattern(name, rel_path, patterns)
