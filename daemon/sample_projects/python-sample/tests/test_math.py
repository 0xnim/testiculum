"""Sample Python tests for testiculum daemon verification."""

import pytest


def test_addition():
    assert 1 + 1 == 2


def test_subtraction():
    assert 5 - 3 == 2


def test_multiplication():
    assert 3 * 4 == 12


def test_string_upper():
    assert "hello".upper() == "HELLO"


def test_list_reversal():
    assert list(reversed([1, 2, 3])) == [3, 2, 1]


@pytest.mark.parametrize("a,b,expected", [
    (2, 3, 5),
    (0, 0, 0),
    (-1, 1, 0),
    (100, 200, 300),
])
def test_parametrized_add(a, b, expected):
    assert a + b == expected


def test_failing():
    """This test is expected to fail — validates failure reporting."""
    assert 1 == 2  # intentional failure


def test_skip():
    pytest.skip("intentional skip for testing")
