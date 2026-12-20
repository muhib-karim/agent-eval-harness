"""In-memory stock ledger with reservations."""

from __future__ import annotations


class StockError(ValueError):
    """Raised when a stock operation is not valid."""


class Stock:
    """Track quantities of named items and reserve them all-or-nothing."""

    def __init__(self) -> None:
        self._on_hand: dict[str, int] = {}
        self._reserved: dict[str, int] = {}

    def add(self, sku: str, quantity: int) -> None:
        if quantity <= 0:
            raise StockError("quantity must be positive")
        self._on_hand[sku] = self._on_hand.get(sku, 0) + quantity

    def available(self, sku: str) -> int:
        return self._on_hand.get(sku, 0) - self._reserved.get(sku, 0)

    def reserved(self, sku: str) -> int:
        return self._reserved.get(sku, 0)

    def reserve(self, items: dict[str, int]) -> None:
        for sku, quantity in items.items():
            if quantity <= 0:
                raise StockError("quantity must be positive")
            if self._on_hand.get(sku, 0) < quantity:
                raise StockError(f"insufficient stock for {sku}")
            self._reserved[sku] = self._reserved.get(sku, 0) + quantity

    def release(self, items: dict[str, int]) -> None:
        for sku, quantity in items.items():
            if quantity <= 0:
                raise StockError("quantity must be positive")
            if self._reserved.get(sku, 0) < quantity:
                raise StockError(f"cannot release more than reserved for {sku}")
            self._reserved[sku] -= quantity

    def fulfil(self, items: dict[str, int]) -> None:
        for sku, quantity in items.items():
            if quantity <= 0:
                raise StockError("quantity must be positive")
            if self._reserved.get(sku, 0) < quantity:
                raise StockError(f"cannot fulfil more than reserved for {sku}")
            self._reserved[sku] -= quantity
            self._on_hand[sku] -= quantity
