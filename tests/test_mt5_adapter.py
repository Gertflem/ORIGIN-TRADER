"""Tests for the MT5 adapter using a fake MetaTrader5 module.

The fake records every call, so the tests can also prove which MT5 functions
the adapter touches. No real terminal is needed.
"""

import importlib
import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from origin_trader.market.adapter import MarketDataError, Timeframe


def build_fake(*, trade_mode=0, connected=True, initialize_ok=True, rates=()):
    fake = ModuleType("MetaTrader5")
    fake.TIMEFRAME_M5 = 5
    fake.TIMEFRAME_H1 = 16385
    fake.ACCOUNT_TRADE_MODE_DEMO = 0
    fake.calls = []

    def record(name, result):
        def function(*args, **kwargs):
            fake.calls.append((name, args, kwargs))
            return result(*args, **kwargs) if callable(result) else result

        return function

    fake.initialize = record("initialize", initialize_ok)
    fake.shutdown = record("shutdown", None)
    fake.last_error = record("last_error", (-6, "Authorization failed"))
    fake.terminal_info = record(
        "terminal_info", SimpleNamespace(connected=connected, build=6363)
    )
    fake.account_info = record(
        "account_info",
        SimpleNamespace(trade_mode=trade_mode, server="Demo-Server", company="Co"),
    )
    fake.symbol_select = record("symbol_select", True)
    fake.symbol_info = record("symbol_info", SimpleNamespace(digits=2, point=0.01))
    fake.symbol_info_tick = record("symbol_info_tick", SimpleNamespace(time=1796187826))
    fake.copy_rates_from_pos = record("copy_rates_from_pos", list(rates))
    return fake


def load_adapter(fake):
    sys.modules.pop("origin_trader.market.mt5_adapter", None)
    return importlib.import_module("origin_trader.market.mt5_adapter")


class MT5AdapterTests(unittest.TestCase):

    def run_with(self, **fake_options):
        fake = build_fake(**fake_options)
        patcher = patch.dict(sys.modules, {"MetaTrader5": fake})
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake, load_adapter(fake)

    def test_connects_to_a_demo_account_and_reports_identity(self):
        fake, module = self.run_with()
        source = module.MT5BarSource(r"C:\MT5\terminal64.exe")
        identity = source.connect()
        self.assertEqual(identity.server_name, "Demo-Server")
        self.assertTrue(identity.is_demo)
        self.assertEqual(identity.terminal_build, 6363)
        self.assertEqual(fake.calls[0], ("initialize", (), {"path": r"C:\MT5\terminal64.exe"}))

    def test_refuses_a_non_demo_account_and_shuts_down(self):
        fake, module = self.run_with(trade_mode=2)
        source = module.MT5BarSource()
        with self.assertRaisesRegex(MarketDataError, "not a demo"):
            source.connect()
        self.assertIn("shutdown", [name for name, _, _ in fake.calls])
        with self.assertRaises(MarketDataError):
            source.identity()

    def test_a_disconnected_terminal_is_rejected(self):
        _, module = self.run_with(connected=False)
        with self.assertRaisesRegex(MarketDataError, "not connected"):
            module.MT5BarSource().connect()

    def test_failed_initialize_reports_the_mt5_error(self):
        _, module = self.run_with(initialize_ok=False)
        with self.assertRaisesRegex(MarketDataError, "Authorization failed"):
            module.MT5BarSource().connect()

    def test_use_before_connect_fails(self):
        _, module = self.run_with()
        with self.assertRaises(MarketDataError):
            module.MT5BarSource().bars_from_position("XAUUSD", Timeframe.M5, 0, 1)

    def test_bars_are_converted_and_timeframe_is_mapped(self):
        rows = [
            {"time": 1796187300, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5,
             "tick_volume": 7, "spread": 20, "real_volume": 0},
            {"time": 1796187600, "open": 1.5, "high": 2.5, "low": 1.0, "close": 2.0,
             "tick_volume": 9, "spread": 21, "real_volume": 0},
        ]
        fake, module = self.run_with(rates=rows)
        source = module.MT5BarSource()
        source.connect()
        bars = source.bars_from_position("XAUUSD", Timeframe.H1, 1, 2)
        self.assertEqual([bar.time for bar in bars], [1796187300, 1796187600])
        self.assertEqual(bars[1].spread, 21)
        self.assertEqual(
            fake.calls[-1], ("copy_rates_from_pos", ("XAUUSD", 16385, 1, 2), {})
        )

    def test_missing_rates_raise_with_the_mt5_error(self):
        fake, module = self.run_with()
        fake.copy_rates_from_pos = lambda *args, **kwargs: None
        source = module.MT5BarSource()
        source.connect()
        with self.assertRaisesRegex(MarketDataError, "Authorization failed"):
            source.bars_from_position("XAUUSD", Timeframe.M5, 0, 5)

    def test_symbol_tick_and_close(self):
        fake, module = self.run_with()
        source = module.MT5BarSource()
        source.connect()
        info = source.symbol_info("XAUUSD")
        self.assertEqual((info.digits, info.point), (2, 0.01))
        self.assertEqual(source.last_tick_server_time("XAUUSD"), 1796187826)
        source.close()
        source.close()
        self.assertEqual([name for name, _, _ in fake.calls].count("shutdown"), 1)
        with self.assertRaises(MarketDataError):
            source.last_tick_server_time("XAUUSD")

    def test_only_read_only_mt5_functions_are_ever_called(self):
        fake, module = self.run_with(rates=[])
        source = module.MT5BarSource()
        source.connect()
        source.symbol_info("XAUUSD")
        source.last_tick_server_time("XAUUSD")
        source.bars_from_position("XAUUSD", Timeframe.M5, 0, 1)
        source.close()
        allowed = {
            "initialize", "shutdown", "last_error", "terminal_info", "account_info",
            "symbol_select", "symbol_info", "symbol_info_tick", "copy_rates_from_pos",
        }
        self.assertLessEqual({name for name, _, _ in fake.calls}, allowed)


if __name__ == "__main__":
    unittest.main()
