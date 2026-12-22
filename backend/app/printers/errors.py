"""What every kind of printer has in common to the bridge."""

from dataclasses import dataclass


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
