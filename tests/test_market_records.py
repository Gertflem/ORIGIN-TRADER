import unittest
from datetime import datetime, timezone

from origin_trader.market.adapter import RawBar
from origin_trader.market.clock import AmbiguousServerTimeError
from origin_trader.market.records import scale_price, to_record, unscale_price


def server_epoch(year, month, day, hour=0, minute=0):
    # Raw MT5 server time: wall-clock time encoded as if it were UTC.
    return int(datetime(year, month, day, hour, minute, tzinfo=timezone.utc).timestamp())


def raw_bar(**changes):
    values = dict(
        time=server_epoch(2026, 12, 2, 5, 0),
        open=3878.38,
        high=3879.71,
        low=3877.53,
        close=3878.62,
        tick_volume=120,
        spread=19,
        real_volume=0,
    )
    values.update(changes)
    return RawBar(**values)


class PriceScalingTests(unittest.TestCase):

    def test_typical_gold_prices_are_exact(self):
        self.assertEqual(scale_price(3878.38, 2), 387838)
        self.assertEqual(scale_price(3870.99, 2), 387099)
        self.assertEqual(scale_price(1.10225, 5), 110225)
        self.assertEqual(scale_price(159.687, 3), 159687)

    def test_round_trip_for_many_prices(self):
        for cents in range(100000, 500000, 37):
            price = cents / 100
            self.assertEqual(unscale_price(scale_price(price, 2), 2), price)

    def test_extra_decimals_are_rejected_not_rounded(self):
        with self.assertRaises(ValueError):
            scale_price(1.005, 2)
        with self.assertRaises(ValueError):
            scale_price(3878.385, 2)

    def test_non_finite_zero_and_negative_are_rejected(self):
        for bad in (float("nan"), float("inf"), float("-inf"), 0.0, -1.0):
            with self.assertRaises(ValueError):
                scale_price(bad, 2)

    def test_wrong_types_and_digits_are_rejected(self):
        with self.assertRaises(TypeError):
            scale_price("3878.38", 2)
        with self.assertRaises(TypeError):
            scale_price(True, 2)
        for digits in (-1, 9, 2.0, True):
            with self.assertRaises(ValueError):
                scale_price(3878.38, digits)


class ToRecordTests(unittest.TestCase):

    def test_converts_prices_and_both_times(self):
        record = to_record(raw_bar(), digits=2)
        self.assertEqual(record.open_i, 387838)
        self.assertEqual(record.high_i, 387971)
        self.assertEqual(record.low_i, 387753)
        self.assertEqual(record.close_i, 387862)
        self.assertEqual(record.open_time_server, server_epoch(2026, 12, 2, 5, 0))
        # December: the server is UTC+2, so 05:00 server time is 03:00 UTC.
        self.assertEqual(record.open_time_utc, server_epoch(2026, 12, 2, 3, 0))
        self.assertEqual((record.tick_volume, record.spread_points, record.real_volume), (120, 19, 0))

    def test_summer_time_uses_plus_three(self):
        record = to_record(raw_bar(time=server_epoch(2026, 7, 1, 12, 0)), digits=2)
        self.assertEqual(record.open_time_utc, server_epoch(2026, 7, 1, 9, 0))

    def test_bar_inside_a_clock_change_hour_is_refused(self):
        with self.assertRaises(AmbiguousServerTimeError):
            to_record(raw_bar(time=server_epoch(2026, 10, 25, 3, 30)), digits=2)

    def test_bad_values_are_refused(self):
        with self.assertRaises(ValueError):
            to_record(raw_bar(open=float("nan")), digits=2)
        with self.assertRaises(ValueError):
            to_record(raw_bar(tick_volume=-1), digits=2)
        with self.assertRaises(ValueError):
            to_record(raw_bar(spread=-5), digits=2)
        with self.assertRaises(ValueError):
            to_record(raw_bar(close=3878.385), digits=2)


if __name__ == "__main__":
    unittest.main()
