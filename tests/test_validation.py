import math

import pytest

from aqman.validation import finite_number, positive_finite_number


@pytest.mark.parametrize("value", ["abc", None, [1]])
def test_non_numeric_values_are_rejected(value) -> None:
    with pytest.raises(ValueError, match="Dose must be a number."):
        positive_finite_number(value, "Dose")
    with pytest.raises(ValueError, match="Dose must be a number."):
        finite_number(value, "Dose")


@pytest.mark.parametrize("value", [0, -1, math.inf, math.nan])
def test_positive_finite_number_rejects_non_positive_and_non_finite(value) -> None:
    with pytest.raises(ValueError, match="Dose must be greater than zero."):
        positive_finite_number(value, "Dose")


@pytest.mark.parametrize("value", [math.inf, -math.inf, math.nan])
def test_finite_number_rejects_non_finite_values(value) -> None:
    with pytest.raises(ValueError, match="Dose must be a finite number."):
        finite_number(value, "Dose")


def test_valid_numbers_are_converted_to_float() -> None:
    assert positive_finite_number("2.5", "Dose") == 2.5
    assert finite_number(-3, "Value") == -3.0
