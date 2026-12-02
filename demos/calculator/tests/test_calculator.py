import pytest

from src.calculator import add, divide, subtract


def test_add():
    assert add(2, 3) == 5
    assert add(-2, 2) == 0


@pytest.mark.parametrize('a,b,expected', [(8, 3, 5), (3, 8, -5), (-2, -3, 1), (4, 0, 4), (2.5, 1.25, 1.25)])
def test_subtract(a, b, expected):
    assert subtract(a, b) == expected


def test_divide():
    assert divide(9, 2) == 4.5


def test_divide_by_zero():
    with pytest.raises(ValueError, match='Cannot divide by zero'):
        divide(5, 0)
