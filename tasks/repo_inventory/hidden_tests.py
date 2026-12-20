import pytest
from inventory.stock import Stock, StockError


def make_stock() -> Stock:
    stock = Stock()
    stock.add("bolt", 10)
    stock.add("nut", 5)
    return stock


def test_reserve_success_updates_available() -> None:
    stock = make_stock()
    stock.reserve({"bolt": 4, "nut": 2})
    assert stock.available("bolt") == 6
    assert stock.available("nut") == 3


def test_reserve_rejects_more_than_available_after_earlier_reservation() -> None:
    stock = make_stock()
    stock.reserve({"bolt": 7})
    with pytest.raises(StockError):
        stock.reserve({"bolt": 4})
    assert stock.reserved("bolt") == 7


def test_reserve_accepts_exact_available_after_earlier_reservation() -> None:
    stock = make_stock()
    stock.reserve({"bolt": 7})
    stock.reserve({"bolt": 3})
    assert stock.available("bolt") == 0


def test_failed_reserve_leaves_nothing_reserved() -> None:
    stock = make_stock()
    with pytest.raises(StockError):
        stock.reserve({"bolt": 2, "nut": 99})
    assert stock.reserved("bolt") == 0
    assert stock.reserved("nut") == 0
    assert stock.available("bolt") == 10


def test_failed_reserve_after_existing_reservation_changes_nothing() -> None:
    stock = make_stock()
    stock.reserve({"bolt": 2})
    with pytest.raises(StockError):
        stock.reserve({"bolt": 1, "nut": 6})
    assert stock.reserved("bolt") == 2
    assert stock.reserved("nut") == 0


def test_reserve_unknown_sku_raises_and_changes_nothing() -> None:
    stock = make_stock()
    with pytest.raises(StockError):
        stock.reserve({"bolt": 1, "washer": 1})
    assert stock.reserved("bolt") == 0


@pytest.mark.parametrize("quantity", [0, -1, -50])
def test_reserve_rejects_non_positive_quantity(quantity: int) -> None:
    stock = make_stock()
    with pytest.raises(StockError):
        stock.reserve({"bolt": 1, "nut": quantity})
    assert stock.reserved("bolt") == 0


def test_reserve_empty_mapping_is_noop() -> None:
    stock = make_stock()
    stock.reserve({})
    assert stock.available("bolt") == 10


def test_add_and_release_keep_working() -> None:
    stock = make_stock()
    stock.reserve({"nut": 5})
    stock.release({"nut": 2})
    assert stock.available("nut") == 2
    stock.add("nut", 3)
    assert stock.available("nut") == 5
    with pytest.raises(StockError):
        stock.add("nut", 0)
    with pytest.raises(StockError):
        stock.release({"nut": 6})
    assert stock.reserved("nut") == 3


def test_fulfil_validates_and_updates() -> None:
    stock = make_stock()
    stock.reserve({"bolt": 5})
    with pytest.raises(StockError):
        stock.fulfil({"bolt": 6})
    assert stock.available("bolt") == 5
    stock.fulfil({"bolt": 5})
    assert stock.available("bolt") == 5
    assert stock.reserved("bolt") == 0


def test_available_of_unknown_sku_is_zero() -> None:
    assert Stock().available("missing") == 0
