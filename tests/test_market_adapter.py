import csv
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from origin_trader.market.adapter import (
    MarketDataError,
    RawBar,
    ReplayBarSource,
    SourceIdentity,
    SymbolInfo,
    Timeframe,
)

IDENTITY = SourceIdentity(
    server_name="Test-Server", company="Test Co", terminal_build=1, is_demo=True
)
SYMBOL = SymbolInfo(name="XAUUSD", digits=2, point=0.01)


def make_bars(count, start=1_000_000, step=300):
    return [
        RawBar(
            time=start + index * step,
            open=100.0 + index,
            high=101.0 + index,
            low=99.0 + index,
            close=100.5 + index,
            tick_volume=10 + index,
            spread=20,
            real_volume=0,
        )
        for index in range(count)
    ]


def make_source(bars):
    return ReplayBarSource(
        identity=IDENTITY,
        symbols=[SYMBOL],
        bars={("XAUUSD", Timeframe.M5): bars},
        last_tick_server_time=2_000_000,
    )


class ReplayBarSourceTests(unittest.TestCase):

    def test_position_zero_returns_the_newest_bars_in_chronological_order(self):
        bars = make_bars(10)
        source = make_source(bars)
        result = source.bars_from_position("XAUUSD", Timeframe.M5, 0, 3)
        self.assertEqual(result, bars[-3:])

    def test_start_position_skips_the_newest_bars(self):
        bars = make_bars(10)
        source = make_source(bars)
        result = source.bars_from_position("XAUUSD", Timeframe.M5, 1, 3)
        self.assertEqual(result, bars[-4:-1])

    def test_count_larger_than_history_returns_everything_available(self):
        bars = make_bars(4)
        source = make_source(bars)
        self.assertEqual(source.bars_from_position("XAUUSD", Timeframe.M5, 0, 50), bars)

    def test_position_beyond_history_returns_nothing(self):
        source = make_source(make_bars(4))
        self.assertEqual(source.bars_from_position("XAUUSD", Timeframe.M5, 4, 5), [])
        self.assertEqual(source.bars_from_position("XAUUSD", Timeframe.M5, 99, 5), [])

    def test_invalid_arguments_are_rejected(self):
        source = make_source(make_bars(4))
        for start_pos, count in ((-1, 1), (0, 0), (0, -2), (1.5, 1), (0, True)):
            with self.assertRaises(ValueError):
                source.bars_from_position("XAUUSD", Timeframe.M5, start_pos, count)

    def test_unknown_symbol_or_timeframe_fails_clearly(self):
        source = make_source(make_bars(4))
        with self.assertRaises(MarketDataError):
            source.symbol_info("EURUSD")
        with self.assertRaises(MarketDataError):
            source.bars_from_position("XAUUSD", Timeframe.H1, 0, 1)

    def test_bars_must_be_strictly_increasing(self):
        bars = make_bars(3)
        bars[2] = replace(bars[2], time=bars[1].time)
        with self.assertRaises(MarketDataError):
            make_source(bars)

    def test_closed_source_rejects_further_use(self):
        source = make_source(make_bars(4))
        source.close()
        with self.assertRaises(MarketDataError):
            source.bars_from_position("XAUUSD", Timeframe.M5, 0, 1)
        with self.assertRaises(MarketDataError):
            source.identity()

    def test_identity_symbol_and_tick_time(self):
        source = make_source(make_bars(4))
        self.assertEqual(source.identity(), IDENTITY)
        self.assertEqual(source.symbol_info("XAUUSD"), SYMBOL)
        self.assertEqual(source.last_tick_server_time("XAUUSD"), 2_000_000)

    def test_csv_loading_matches_the_spike_file_layout(self):
        bars = make_bars(3)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "bars.csv"
            with open(path, "w", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(
                    ["time", "open", "high", "low", "close", "tick_volume", "spread", "real_volume"]
                )
                for bar in bars:
                    writer.writerow(
                        [bar.time, bar.open, bar.high, bar.low, bar.close,
                         bar.tick_volume, bar.spread, bar.real_volume]
                    )
            self.assertEqual(ReplayBarSource.load_csv(path), bars)

    def test_timeframe_seconds(self):
        self.assertEqual(Timeframe.M5.seconds, 300)
        self.assertEqual(Timeframe.H1.seconds, 3600)


if __name__ == "__main__":
    unittest.main()
