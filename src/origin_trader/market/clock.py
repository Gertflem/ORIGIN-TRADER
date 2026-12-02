"""Broker server clock handling for MetaTrader 5 timestamps.

MT5 hands back server wall-clock time encoded as if it were UTC epoch seconds.
For the MetaQuotes-Demo server, observed on 2026-12-02, the server clock follows
European daylight saving: UTC+2 in winter and UTC+3 in summer, switching at
01:00 UTC on the last Sunday of March and of October.

This module converts between that raw server time and true UTC. It fails closed:
wall-clock times that are ambiguous or impossible around a clock change raise an
error instead of guessing. The assumption is specific to one server. It must be
re-checked for any other broker before its data is trusted.
"""

from datetime import datetime, timedelta, timezone
from functools import lru_cache

WINTER_OFFSET_SECONDS = 2 * 3600
SUMMER_OFFSET_SECONDS = 3 * 3600


class ServerClockError(ValueError):
    """Base class for server clock problems."""


class AmbiguousServerTimeError(ServerClockError):
    """A server wall-clock time that occurs twice (clocks going back)."""


class NonexistentServerTimeError(ServerClockError):
    """A server wall-clock time that never occurs (clocks going forward)."""


class ClockMismatchError(ServerClockError):
    """The live server time does not match the modelled offset."""


def _require_int(value: object, name: str) -> int:
    if type(value) is not int:
        raise TypeError(f"{name} must be an int number of epoch seconds.")
    return value


def _last_sunday_0100_utc(year: int, month: int) -> int:
    """Epoch seconds of 01:00 UTC on the last Sunday of a month (March or October)."""

    first_of_next_month = datetime(year, month + 1, 1, tzinfo=timezone.utc)
    last_day = first_of_next_month - timedelta(days=1)
    days_back = (last_day.weekday() + 1) % 7  # Monday=0 ... Sunday=6
    sunday = last_day - timedelta(days=days_back)
    return int(sunday.replace(hour=1, minute=0, second=0).timestamp())


@lru_cache(maxsize=None)
def dst_window_utc(year: int) -> tuple[int, int]:
    """Return (start, end) of summer time for a UTC year, as epoch seconds.

    Summer time is in effect for start <= t < end.
    """

    return _last_sunday_0100_utc(year, 3), _last_sunday_0100_utc(year, 10)


def server_offset_at_utc(utc_epoch: int) -> int:
    """Server clock offset from UTC, in seconds, at a true UTC instant."""

    _require_int(utc_epoch, "utc_epoch")
    year = datetime.fromtimestamp(utc_epoch, tz=timezone.utc).year
    start, end = dst_window_utc(year)
    return SUMMER_OFFSET_SECONDS if start <= utc_epoch < end else WINTER_OFFSET_SECONDS


def utc_to_server(utc_epoch: int) -> int:
    """Convert a true UTC instant to raw MT5 server time."""

    return _require_int(utc_epoch, "utc_epoch") + server_offset_at_utc(utc_epoch)


def server_to_utc(server_epoch: int) -> int:
    """Convert raw MT5 server time to a true UTC instant.

    Raises AmbiguousServerTimeError or NonexistentServerTimeError for server
    times that fall inside a clock change, so no data is silently mislabeled.
    """

    _require_int(server_epoch, "server_epoch")
    matches = []
    for offset in (WINTER_OFFSET_SECONDS, SUMMER_OFFSET_SECONDS):
        candidate = server_epoch - offset
        if server_offset_at_utc(candidate) == offset:
            matches.append(candidate)
    if len(matches) == 1:
        return matches[0]
    when = datetime.fromtimestamp(server_epoch, tz=timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    if not matches:
        raise NonexistentServerTimeError(
            f"Server time {when} never occurs (clocks go forward)."
        )
    raise AmbiguousServerTimeError(
        f"Server time {when} occurs twice (clocks go back)."
    )


def verify_live_offset(
    last_tick_server_epoch: int,
    now_utc_epoch: float,
    tolerance_seconds: int = 300,
) -> float:
    """Check the live server clock against the modelled offset.

    Call only when the market is expected to be open and the tick is fresh;
    a stale tick looks like a mismatch. Returns the difference in seconds
    (server tick time minus modelled server time now). Raises
    ClockMismatchError if it is larger than the tolerance, which also covers a
    wrong PC clock.
    """

    _require_int(last_tick_server_epoch, "last_tick_server_epoch")
    expected_offset = server_offset_at_utc(int(now_utc_epoch))
    difference = last_tick_server_epoch - expected_offset - now_utc_epoch
    if abs(difference) > tolerance_seconds:
        raise ClockMismatchError(
            f"Live server time differs from the modelled clock by "
            f"{difference:.0f} s (tolerance {tolerance_seconds} s)."
        )
    return difference
