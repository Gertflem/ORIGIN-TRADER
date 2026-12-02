"""Exact price storage and conversion from raw MT5 bars.

Prices are stored as integers scaled by the symbol's digits (3878.38 with two
digits becomes 387838), so no floating-point drift can enter the database. A
price that cannot be represented exactly is rejected, never rounded silently.
"""

import math
from dataclasses import dataclass

from origin_trader.market.adapter import RawBar
from origin_trader.market.clock import server_to_utc

MAX_DIGITS = 8
_MAX_SCALED = 2**53


def scale_price(price: float, digits: int) -> int:
    """Convert a price to an exact positive integer count of the smallest unit."""

    if type(digits) is not int or not 0 <= digits <= MAX_DIGITS:
        raise ValueError(f"digits must be an integer from 0 to {MAX_DIGITS}.")
    if isinstance(price, bool) or not isinstance(price, (int, float)):
        raise TypeError("Price must be a number.")
    if not math.isfinite(price) or price <= 0:
        raise ValueError("Price must be finite and greater than zero.")
    factor = 10**digits
    scaled = round(price * factor)
    tolerance = max(1e-9, scaled * 1e-14)
    if abs(price * factor - scaled) > tolerance:
        raise ValueError(f"Price {price!r} has more decimals than {digits} digits allow.")
    if not 1 <= scaled <= _MAX_SCALED:
        raise ValueError("Price is outside the supported range.")
    return scaled


def unscale_price(scaled: int, digits: int) -> float:
    """Convert a stored integer price back to a float for display or analysis."""

    return scaled / 10**digits


def _require_count(value: object, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative integer.")
    return value


@dataclass(frozen=True, slots=True)
class BarRecord:
    """A bar ready for storage: exact prices and a UTC time next to the raw one."""

    open_time_server: int
    open_time_utc: int
    digits: int
    open_i: int
    high_i: int
    low_i: int
    close_i: int
    tick_volume: int
    spread_points: int
    real_volume: int


def to_record(raw: RawBar, digits: int) -> BarRecord:
    """Convert a raw bar, raising ValueError or ServerClockError if it cannot be stored."""

    return BarRecord(
        open_time_server=raw.time,
        open_time_utc=server_to_utc(raw.time),
        digits=digits,
        open_i=scale_price(raw.open, digits),
        high_i=scale_price(raw.high, digits),
        low_i=scale_price(raw.low, digits),
        close_i=scale_price(raw.close, digits),
        tick_volume=_require_count(raw.tick_volume, "tick_volume"),
        spread_points=_require_count(raw.spread, "spread"),
        real_volume=_require_count(raw.real_volume, "real_volume"),
    )
