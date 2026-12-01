"""Bounded, deterministic calculations for Phil's finance questions."""

from decimal import Decimal, localcontext
import re
from typing import Literal

Operation = Literal["mean", "standard_deviation", "variance", "annualized_volatility",
                    "compound_return", "percent_change", "cagr"]
_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)%?")


def finance_calculate(
    operation: Operation,
    values: list[str],
    basis: Literal["sample", "population"] = "sample",
    periods_per_year: int = 0,
    years: str = "",
) -> dict:
    """Calculate finance statistics without rounding inputs.

    Provide the actual numbers as strings, with no currency signs or commas. Include %
    on every input if all are percentages. For compound_return, undecorated inputs are
    decimal returns (0.05 means 5%). For percent_change and cagr use [initial, final].
    Use sample (n-1) or population (n) for dispersion. For annualized_volatility provide
    periods_per_year (12 monthly, 52 weekly, 252 trading days) and for cagr provide years.
    """
    try:
        return _calculate(operation, values, basis, periods_per_year, years)
    except ValueError as error:
        return {"error": str(error)}


def _calculate(operation, values, basis, periods_per_year, years):
    if not 1 <= len(values) <= 512:
        raise ValueError("Provide 1 to 512 observations.")
    inputs = [value.strip() for value in values]
    if any(len(value) > 40 or not _NUMBER.fullmatch(value) for value in inputs):
        raise ValueError("Use finite numbers, optionally with %, without commas or currency symbols.")
    percent = inputs[0].endswith("%")
    if any(value.endswith("%") != percent for value in inputs):
        raise ValueError("Use consistent units for all observations.")
    if basis not in ("sample", "population"):
        raise ValueError("Choose sample or population.")

    with localcontext(prec=40):
        numbers = [Decimal(value.removesuffix("%")) for value in inputs]
        size = len(numbers)
        unit = "number"
        details = {"observations": size}
        if operation in ("mean", "variance", "standard_deviation", "annualized_volatility"):
            mean = sum(numbers) / size
            result = mean
            formula = r"\bar{x} = \frac{1}{n}\sum_{i=1}^n x_i"
            unit = "percent" if percent else "number"
            if operation != "mean":
                divisor = size - (basis == "sample")
                if not divisor:
                    raise ValueError("Sample dispersion requires at least two observations.")
                squared_deviations = sum((value - mean) ** 2 for value in numbers)
                variance = squared_deviations / divisor
                details.update(basis=basis, mean=str(mean), sum_squared_deviations=str(squared_deviations),
                               divisor=divisor)
                denominator = "n-1" if basis == "sample" else "n"
                fraction = r"\frac{\sum_{i=1}^n (x_i-\bar{x})^2}{" + denominator + "}"
                if operation == "variance":
                    result, formula = variance, fraction
                    unit = "percentage points squared" if percent else "units squared"
                else:
                    result, formula = variance.sqrt(), r"\sqrt{" + fraction + "}"
                    unit = "percentage points" if percent else "number"
                    if operation == "annualized_volatility":
                        if not 1 <= periods_per_year <= 366:
                            raise ValueError("Provide the number of return periods per year (1 to 366).")
                        result *= Decimal(periods_per_year).sqrt()
                        formula += r"\sqrt{P}"
                        details["periods_per_year"] = periods_per_year
        elif operation == "compound_return":
            result = Decimal(1)
            for rate in numbers:
                rate = rate / 100 if percent else rate
                if rate < -1:
                    raise ValueError("A simple period return cannot be below -100%.")
                result *= 1 + rate
            result, unit, formula = (result - 1) * 100, "percent", r"\prod_{i=1}^n (1+r_i)-1"
        elif operation in ("percent_change", "cagr"):
            if size != 2 or numbers[0] <= 0:
                raise ValueError("Provide a positive starting value and an ending value.")
            ratio = numbers[1] / numbers[0]
            formula = r"\frac{V_{end}}{V_{start}}-1"
            if operation == "cagr":
                if len(years) > 12 or not _NUMBER.fullmatch(years) or years.endswith("%"):
                    raise ValueError("Provide a positive number of years for CAGR.")
                duration = Decimal(years)
                if not Decimal("0.01") <= duration <= 200 or ratio <= 0:
                    raise ValueError("CAGR requires a positive ending value and 0.01 to 200 years.")
                ratio **= 1 / duration
                formula = r"\left(\frac{V_{end}}{V_{start}}\right)^{1/t}-1"
                details["years"] = years
            result, unit = (ratio - 1) * 100, "percent"
        else:
            raise ValueError("Choose a supported calculation.")
        return {"operation": operation, "value": str(result.normalize()), "unit": unit,
                "formula_latex": formula, **details}
