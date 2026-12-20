from inventory.stock import Stock


def test_add_reserve_and_available() -> None:
    stock = Stock()
    stock.add("bolt", 10)
    stock.reserve({"bolt": 4})
    assert stock.available("bolt") == 6
    assert stock.reserved("bolt") == 4


def test_fulfil_reduces_on_hand() -> None:
    stock = Stock()
    stock.add("nut", 5)
    stock.reserve({"nut": 2})
    stock.fulfil({"nut": 2})
    assert stock.available("nut") == 3
    assert stock.reserved("nut") == 0


def test_release_frees_stock() -> None:
    stock = Stock()
    stock.add("washer", 3)
    stock.reserve({"washer": 3})
    stock.release({"washer": 1})
    assert stock.available("washer") == 1
