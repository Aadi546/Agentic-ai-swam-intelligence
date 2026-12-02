import pytest

from src.service import checkout


def test_standard_checkout():
    assert checkout(100, 0.1)["total"] == 110


def test_guest_checkout():
    assert checkout(100)["total"] == 100


def test_free_order():
    assert checkout(0)["total"] == 0


def test_invalid_subtotal():
    with pytest.raises(ValueError):
        checkout(-1)
