"""Market data source interface and a replay source for tests.

Nothing in this file imports MetaTrader5. The real terminal is reached only
through ``origin_trader.market.mt5_adapter``. Everything else depends on the
``BarSource`` protocol below, so the collector can be tested without a terminal.

Timestamps in ``RawBar`` are raw MT5 server time, exactly as the terminal
returns them. Convert with ``origin_trader.market.clock`` before treating them
as UTC.
"""

import csv
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol


class MarketDataError(RuntimeError):
    """Raised when market data cannot be obtained or is unusable."""


class Timeframe(Enum):
    M5 = 300
    H1 = 3600

    @property
    def seconds(self) -> int:
        return self.value


@dataclass(frozen=True, slots=True)
class RawBar:
    """One candle exactly as the source reported it."""

    time: int
    open: float
    high: float
    low: float
    close: float
    tick_volume: int
    spread: int
    real_volume: int


@dataclass(frozen=True, slots=True)
class SourceIdentity:
    server_name: str
    company: str
    terminal_build: int
    is_demo: bool


@dataclass(frozen=True, slots=True)
class SymbolInfo:
    name: str
    digits: int
    point: float


class BarSource(Protocol):
    """Read-only market data. No method here can place or change a trade."""

    def identity(self) -> SourceIdentity: ...

    def symbol_info(self, symbol: str) -> SymbolInfo: ...

    def last_tick_server_time(self, symbol: str) -> int:
        """Raw server time of the most recent tick."""
        ...

    def bars_from_position(
        self, symbol: str, timeframe: Timeframe, start_pos: int, count: int
    ) -> list[RawBar]:
        """Return up to ``count`` bars in chronological order.

        Position 0 is the newest bar, which may still be forming. The returned
        list ends at position ``start_pos`` and reaches back from there.
        """
        ...

    def close(self) -> None: ...


class ReplayBarSource:
    """Serves bars from memory or CSV files, following MT5's position rules."""

    def __init__(
        self,
        *,
        identity: SourceIdentity,
        symbols: Sequence[SymbolInfo],
        bars: dict[tuple[str, Timeframe], Sequence[RawBar]],
        last_tick_server_time: int,
    ):
        self._identity = identity
        self._symbols = {info.name: info for info in symbols}
        self._bars: dict[tuple[str, Timeframe], list[RawBar]] = {}
        for key, series in bars.items():
            ordered = list(series)
            times = [bar.time for bar in ordered]
            if any(later <= earlier for earlier, later in zip(times, times[1:])):
                raise MarketDataError(
                    "Replay bars must be strictly increasing in time."
                )
            self._bars[key] = ordered
        self._last_tick = last_tick_server_time
        self._closed = False

    @staticmethod
    def load_csv(path: str | Path) -> list[RawBar]:
        """Read a CSV with the columns written by the MT5 spike script."""

        with open(path, newline="") as handle:
            reader = csv.DictReader(handle)
            return [
                RawBar(
                    time=int(row["time"]),
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    tick_volume=int(row["tick_volume"]),
                    spread=int(row["spread"]),
                    real_volume=int(row["real_volume"]),
                )
                for row in reader
            ]

    def _ensure_open(self) -> None:
        if self._closed:
            raise MarketDataError("Replay source is closed.")

    def identity(self) -> SourceIdentity:
        self._ensure_open()
        return self._identity

    def symbol_info(self, symbol: str) -> SymbolInfo:
        self._ensure_open()
        try:
            return self._symbols[symbol]
        except KeyError:
            raise MarketDataError(f"Unknown symbol: {symbol!r}") from None

    def last_tick_server_time(self, symbol: str) -> int:
        self._ensure_open()
        self.symbol_info(symbol)
        return self._last_tick

    def bars_from_position(
        self, symbol: str, timeframe: Timeframe, start_pos: int, count: int
    ) -> list[RawBar]:
        self._ensure_open()
        if type(start_pos) is not int or start_pos < 0:
            raise ValueError("start_pos must be a non-negative integer.")
        if type(count) is not int or count < 1:
            raise ValueError("count must be a positive integer.")
        try:
            series = self._bars[(symbol, timeframe)]
        except KeyError:
            raise MarketDataError(
                f"No replay data for {symbol!r} {timeframe.name}."
            ) from None
        end = len(series) - start_pos
        if end <= 0:
            return []
        return list(series[max(0, end - count) : end])

    def close(self) -> None:
        self._closed = True
