import unittest
from datetime import datetime, timezone

from origin_trader.market.clock import (
    AmbiguousServerTimeError,
    ClockMismatchError,
    NonexistentServerTimeError,
    dst_window_utc,
    server_offset_at_utc,
    server_to_utc,
    utc_to_server,
    verify_live_offset,
)


def utc(year, month, day, hour=0, minute=0, second=0):
    return int(
        datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc).timestamp()
    )


class ClockTests(unittest.TestCase):

    def test_dst_windows_match_european_clock_changes(self):
        self.assertEqual(dst_window_utc(2025), (utc(2025, 3, 30, 1), utc(2025, 10, 26, 1)))
        self.assertEqual(dst_window_utc(2026), (utc(2026, 3, 29, 1), utc(2026, 10, 25, 1)))

    def test_offsets_in_winter_and_summer(self):
        self.assertEqual(server_offset_at_utc(utc(2026, 12, 2)), 2 * 3600)
        self.assertEqual(server_offset_at_utc(utc(2026, 1, 15)), 2 * 3600)
        self.assertEqual(server_offset_at_utc(utc(2026, 7, 1)), 3 * 3600)

    def test_offset_switches_exactly_at_the_boundaries(self):
        start, end = dst_window_utc(2026)
        self.assertEqual(server_offset_at_utc(start - 1), 2 * 3600)
        self.assertEqual(server_offset_at_utc(start), 3 * 3600)
        self.assertEqual(server_offset_at_utc(end - 1), 3 * 3600)
        self.assertEqual(server_offset_at_utc(end), 2 * 3600)

    def test_spike_measurement_converts_to_the_real_utc_time(self):
        # Observed 2026-12-02: raw last tick 1796187826 while real UTC was 03:03:46.
        self.assertEqual(server_to_utc(1796187826), utc(2026, 12, 2, 3, 3, 46))

    def test_round_trip_outside_clock_changes(self):
        ambiguous = []
        for year in (2025, 2026):
            _, end = dst_window_utc(year)
            ambiguous.append((end - 3600, end + 3600))
        step = 17 * 60
        checked = 0
        for instant in range(utc(2025, 1, 1), utc(2027, 1, 1), step):
            if any(low <= instant < high for low, high in ambiguous):
                continue
            self.assertEqual(server_to_utc(utc_to_server(instant)), instant)
            checked += 1
        self.assertGreater(checked, 60000)

    def test_ambiguous_server_time_when_clocks_go_back_is_rejected(self):
        # 2026-10-25: server wall time 03:00-04:00 happens twice.
        raw = utc(2026, 10, 25, 3, 30)
        with self.assertRaises(AmbiguousServerTimeError):
            server_to_utc(raw)

    def test_nonexistent_server_time_when_clocks_go_forward_is_rejected(self):
        # 2026-03-29: server wall time 03:00-04:00 never happens.
        raw = utc(2026, 3, 29, 3, 30)
        with self.assertRaises(NonexistentServerTimeError):
            server_to_utc(raw)

    def test_times_just_outside_the_clock_change_convert_correctly(self):
        # 2026-10-25 02:59:59 server time is unambiguous summer time (UTC+3).
        self.assertEqual(server_to_utc(utc(2026, 10, 25, 2, 59, 59)), utc(2026, 10, 24, 23, 59, 59))
        # 2026-10-25 04:00:00 server time is unambiguous winter time (UTC+2).
        self.assertEqual(server_to_utc(utc(2026, 10, 25, 4, 0, 0)), utc(2026, 10, 25, 2, 0, 0))
        # 2026-03-29 04:00:00 server time is the first summer-time instant (UTC+3).
        self.assertEqual(server_to_utc(utc(2026, 3, 29, 4, 0, 0)), utc(2026, 3, 29, 1, 0, 0))

    def test_trading_hours_never_hit_ambiguous_times(self):
        # The market is closed Sunday until 01:00 Monday server time, so the
        # clock-change hour never contains bars. Check the Saturday/Sunday hours
        # around both 2026 changes only affect closed-market times.
        for raw in (utc(2026, 10, 25, 3, 30), utc(2026, 3, 29, 3, 30)):
            self.assertEqual(datetime.fromtimestamp(raw, tz=timezone.utc).weekday(), 6)

    def test_non_integer_epoch_is_rejected(self):
        for bad in (1.5, "1796187826", None, True):
            with self.assertRaises(TypeError):
                server_to_utc(bad)
            with self.assertRaises(TypeError):
                server_offset_at_utc(bad)

    def test_live_offset_accepts_a_fresh_tick(self):
        now = utc(2026, 12, 2, 3, 3, 46) + 0.4
        difference = verify_live_offset(1796187826, now)
        self.assertLess(abs(difference), 1)

    def test_live_offset_rejects_a_wrong_hour(self):
        now = utc(2026, 12, 2, 3, 3, 46)
        with self.assertRaises(ClockMismatchError):
            verify_live_offset(1796187826 + 3600, now)
        with self.assertRaises(ClockMismatchError):
            verify_live_offset(1796187826 - 3600, now)

    def test_live_offset_rejects_a_wrong_pc_clock(self):
        # PC clock 20 minutes slow: the tick looks 20 minutes in the future.
        now = utc(2026, 12, 2, 3, 3, 46) - 1200
        with self.assertRaises(ClockMismatchError):
            verify_live_offset(1796187826, now)


if __name__ == "__main__":
    unittest.main()
