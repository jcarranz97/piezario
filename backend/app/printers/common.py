"""What every kind of printer has in common to the bridge."""

from dataclasses import dataclass
from typing import Any, BinaryIO, Protocol


class PrinterError(Exception):
    """The printer did not answer, or not as its kind does."""


@dataclass(frozen=True)
class Identity:
    """What a printer says it is."""

    name: str
    model: str
    serial: str | None
    firmware: str | None
    nozzles: list[float]


class Voice(Protocol):
    """All a printer of any kind can be asked and told (FR-314)."""

    def status(self) -> dict[str, Any]:
        """How it is now."""
        ...

    def upload(self, source: BinaryIO, filename: str, sha256: str) -> None:
        """Put a file among its own. Prints nothing."""
        ...

    def start(
        self, filename: str, plate: int, tools: dict[int, int], options: dict[str, Any]
    ) -> None:
        """Print an uploaded file, each slot from the place given for it."""
        ...

    def command(self, what: str) -> None:
        """Pause, resume or cancel what is printing."""
        ...

    def ending(self, filename: str, *, seen: bool) -> tuple[str, int | None] | None:
        """How the print of a file ended, and its seconds; None if it has not.

        ``seen`` says whether it was ever caught printing it.
        """
        ...
