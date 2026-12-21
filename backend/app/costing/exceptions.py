"""Errors of the cost card and of setting a price."""

from decimal import Decimal

from app.exceptions import AppExceptionError


class NothingToPriceError(AppExceptionError):
    """No rate, no slice data and no priced supplies (FR-144)."""

    def __init__(self) -> None:
        super().__init__(
            "NOTHING_TO_PRICE",
            "This project has nothing to price yet.",
            status_code=409,
        )


class PriceAbovePartsNeedsConfirmError(AppExceptionError):
    """A kit priced above its components changes what the sale earns."""

    def __init__(
        self,
        *,
        price: Decimal,
        extra_profit: Decimal | None,
        markup_percent: Decimal | None,
    ) -> None:
        super().__init__(
            "PRICE_ABOVE_PARTS_NEEDS_CONFIRM",
            "That price is above the sum of the kit's parts; confirm the new markup.",
            status_code=409,
            details={
                "price": str(price),
                "extra_profit": None if extra_profit is None else str(extra_profit),
                "markup_percent": None
                if markup_percent is None
                else str(markup_percent),
            },
        )


class KitAddsNothingError(AppExceptionError):
    """A kit with no cost of its own has nothing to mark up (FR-142)."""

    def __init__(self) -> None:
        super().__init__(
            "KIT_ADDS_NOTHING",
            "This kit adds no cost of its own, so there is nothing to mark up. "
            "Raise a component's price instead.",
            status_code=409,
        )
