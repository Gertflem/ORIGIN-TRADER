"""The only module allowed to import the MetaTrader5 package.

It exposes read-only market data through the ``BarSource`` interface. It uses
a fixed list of MetaTrader5 calls, enforced by tests, and refuses to connect to
anything except a demo account unless explicitly told otherwise.
"""

import MetaTrader5 as mt5

from origin_trader.market.adapter import (
    MarketDataError,
    RawBar,
    SourceIdentity,
    SymbolInfo,
    Timeframe,
)

_TIMEFRAMES = {
    Timeframe.M5: mt5.TIMEFRAME_M5,
    Timeframe.H1: mt5.TIMEFRAME_H1,
}


class MT5BarSource:
    """Read-only market data from a running MetaTrader 5 terminal."""

    def __init__(self, terminal_path: str | None = None, *, require_demo: bool = True):
        self._terminal_path = terminal_path
        self._require_demo = require_demo
        self._open = False
        self._identity: SourceIdentity | None = None

    def connect(self) -> SourceIdentity:
        if self._terminal_path:
            started = mt5.initialize(path=self._terminal_path)
        else:
            started = mt5.initialize()
        if not started:
            raise MarketDataError(f"Could not connect to MT5: {mt5.last_error()}")
        self._open = True
        try:
            terminal = mt5.terminal_info()
            account = mt5.account_info()
            if terminal is None or account is None:
                raise MarketDataError(
                    f"MT5 returned no terminal or account details: {mt5.last_error()}"
                )
            if not terminal.connected:
                raise MarketDataError("MT5 terminal is not connected to its server.")
            is_demo = account.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO
            if self._require_demo and not is_demo:
                raise MarketDataError(
                    "Refusing to run: the account is not a demo account."
                )
            self._identity = SourceIdentity(
                server_name=str(account.server),
                company=str(account.company),
                terminal_build=int(terminal.build),
                is_demo=is_demo,
            )
            return self._identity
        except BaseException:
            self.close()
            raise

    def _ensure_open(self) -> None:
        if not self._open:
            raise MarketDataError("MT5 source is not connected.")

    def identity(self) -> SourceIdentity:
        self._ensure_open()
        if self._identity is None:
            raise MarketDataError("MT5 source has no identity; call connect() first.")
        return self._identity

    def symbol_info(self, symbol: str) -> SymbolInfo:
        self._ensure_open()
        if not mt5.symbol_select(symbol, True):
            raise MarketDataError(f"Symbol {symbol!r} unavailable: {mt5.last_error()}")
        info = mt5.symbol_info(symbol)
        if info is None:
            raise MarketDataError(f"No symbol info for {symbol!r}: {mt5.last_error()}")
        return SymbolInfo(name=symbol, digits=int(info.digits), point=float(info.point))

    def last_tick_server_time(self, symbol: str) -> int:
        self._ensure_open()
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            raise MarketDataError(f"No tick for {symbol!r}: {mt5.last_error()}")
        return int(tick.time)

    def bars_from_position(
        self, symbol: str, timeframe: Timeframe, start_pos: int, count: int
    ) -> list[RawBar]:
        self._ensure_open()
        if type(start_pos) is not int or start_pos < 0:
            raise ValueError("start_pos must be a non-negative integer.")
        if type(count) is not int or count < 1:
            raise ValueError("count must be a positive integer.")
        rates = mt5.copy_rates_from_pos(
            symbol, _TIMEFRAMES[timeframe], start_pos, count
        )
        if rates is None:
            raise MarketDataError(
                f"Could not read {symbol!r} {timeframe.name} bars: {mt5.last_error()}"
            )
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
            for row in rates
        ]

    def close(self) -> None:
        if self._open:
            self._open = False
            mt5.shutdown()
