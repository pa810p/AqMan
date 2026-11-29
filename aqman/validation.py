import math


def _to_float(value: float, label: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{label} must be a number.") from error


def finite_number(value: float, label: str) -> float:
    number = _to_float(value, label)
    if not math.isfinite(number):
        raise ValueError(f"{label} must be a finite number.")
    return number


def positive_finite_number(value: float, label: str) -> float:
    number = _to_float(value, label)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{label} must be greater than zero.")
    return number
