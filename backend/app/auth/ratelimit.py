"""An in-process sliding-window limiter for login (NFR-012).

One backend replica, so process memory is the whole picture. A second
replica would need this moved to the database.
"""

import time
from collections import defaultdict, deque
from threading import Lock


class SlidingWindowLimiter:
    """Allow ``limit`` hits per ``window`` seconds per key."""

    def __init__(self, limit: int, window: float = 60.0) -> None:
        self.limit = limit
        self.window = window
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def hit(self, key: str) -> bool:
        """Record an attempt; return ``False`` when over the limit."""
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True

    def reset(self) -> None:
        """Forget every key. Used by tests."""
        with self._lock:
            self._hits.clear()
