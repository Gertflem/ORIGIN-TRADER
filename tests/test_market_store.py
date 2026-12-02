import sqlite3
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from origin_trader.market.adapter import Timeframe
from origin_trader.market.records import BarRecord
from origin_trader.market.store import (
    InsertResult,
    MarketDatabaseMissingError,
    MarketStore,
    MarketStoreError,
)

SERVER = "Test-Server"
SYMBOL = "XAUUSD"
BASE = 1_796_000_000  # raw server time, arbitrary but fixed
NOW = 1_796_190_000


def make_record(index, **changes):
    values = dict(
        open_time_server=BASE + index * 300,
        open_time_utc=BASE + index * 300 - 7200,
        digits=2,
        open_i=387800 + index,
        high_i=387900 + index,
        low_i=387700 + index,
        close_i=387850 + index,
        tick_volume=100 + index,
        spread_points=20,
        real_volume=0,
    )
    values.update(changes)
    return BarRecord(**values)


def insert(store, records, batch="batch-1", timeframe=Timeframe.M5, now=NOW):
    return store.insert_bars(
        server_name=SERVER,
        symbol=SYMBOL,
        timeframe=timeframe,
        records=records,
        batch_id=batch,
        collected_at_utc=now,
    )


def read(store, timeframe=Timeframe.M5, **extra):
    return store.read_bars(server_name=SERVER, symbol=SYMBOL, timeframe=timeframe, **extra)


class MarketStoreTests(unittest.TestCase):

    def test_insert_and_read_back_in_order_with_exact_prices(self):
        with MarketStore.initialize(":memory:") as store:
            result = insert(store, [make_record(2), make_record(0), make_record(1)])
            self.assertEqual(result, InsertResult(inserted=3, identical=0, revisions=0))
            bars = read(store)
            self.assertEqual([bar.open_time_server for bar in bars], [BASE, BASE + 300, BASE + 600])
            self.assertEqual(bars[0].open_i, 387800)
            self.assertEqual(bars[0].open, 3878.00)
            self.assertEqual(bars[0].timeframe, "M5")
            self.assertEqual(bars[0].batch_id, "batch-1")

    def test_repeating_an_insert_changes_nothing(self):
        with MarketStore.initialize(":memory:") as store:
            records = [make_record(index) for index in range(5)]
            insert(store, records)
            again = insert(store, records, batch="batch-2", now=NOW + 60)
            self.assertEqual(again, InsertResult(inserted=0, identical=5, revisions=0))
            self.assertEqual(store.count_bars(server_name=SERVER, symbol=SYMBOL, timeframe=Timeframe.M5), 5)
            self.assertEqual({bar.batch_id for bar in read(store)}, {"batch-1"})
            self.assertEqual(store.list_revisions(), [])

    def test_overlapping_batches_only_add_the_new_bars(self):
        with MarketStore.initialize(":memory:") as store:
            insert(store, [make_record(index) for index in range(5)])
            result = insert(store, [make_record(index) for index in range(3, 8)], batch="batch-2")
            self.assertEqual(result, InsertResult(inserted=3, identical=2, revisions=0))
            self.assertEqual(store.count_bars(server_name=SERVER, symbol=SYMBOL, timeframe=Timeframe.M5), 8)

    def test_a_changed_bar_is_recorded_as_a_revision_and_the_original_is_kept(self):
        with MarketStore.initialize(":memory:") as store:
            insert(store, [make_record(0)])
            changed = make_record(0, close_i=387860, high_i=387950)
            result = insert(store, [changed], batch="batch-2", now=NOW + 60)
            self.assertEqual(result, InsertResult(inserted=0, identical=0, revisions=1))
            self.assertEqual(read(store)[0].close_i, 387850)
            revisions = store.list_revisions()
            self.assertEqual(len(revisions), 1)
            self.assertEqual(revisions[0]["stored"]["close_i"], 387850)
            self.assertEqual(revisions[0]["seen"]["close_i"], 387860)
            self.assertEqual(revisions[0]["batch_id"], "batch-2")
            self.assertEqual(revisions[0]["open_time_server"], BASE)

    def test_same_bar_time_on_a_different_server_or_timeframe_is_separate(self):
        with MarketStore.initialize(":memory:") as store:
            insert(store, [make_record(0)])
            other_server = store.insert_bars(
                server_name="Other-Server", symbol=SYMBOL, timeframe=Timeframe.M5,
                records=[make_record(0)], batch_id="b", collected_at_utc=NOW,
            )
            other_timeframe = insert(store, [make_record(0)], timeframe=Timeframe.H1)
            self.assertEqual(other_server.inserted, 1)
            self.assertEqual(other_timeframe.inserted, 1)

    def test_a_bad_bar_rolls_back_the_whole_batch(self):
        with MarketStore.initialize(":memory:") as store:
            good = make_record(0)
            bad = make_record(1, high_i=1)  # high below low violates the database rule
            with self.assertRaises(MarketStoreError):
                insert(store, [good, bad])
            self.assertEqual(store.count_bars(server_name=SERVER, symbol=SYMBOL, timeframe=Timeframe.M5), 0)
            self.assertEqual(insert(store, [good]).inserted, 1)

    def test_database_rules_reject_impossible_bars(self):
        impossible = [
            make_record(0, open_i=0),
            make_record(0, low_i=387900, high_i=387800),
            make_record(0, tick_volume=-1),
            make_record(0, spread_points=-1),
            make_record(0, digits=9),
            make_record(0, close_i=400000),  # above high
        ]
        for record in impossible:
            with MarketStore.initialize(":memory:") as store:
                with self.assertRaises(MarketStoreError, msg=str(record)):
                    insert(store, [record])

    def test_bad_arguments_are_rejected(self):
        with MarketStore.initialize(":memory:") as store:
            with self.assertRaises(ValueError):
                insert(store, [make_record(0)], batch="")
            with self.assertRaises(ValueError):
                insert(store, [make_record(0)], now=0)
            with self.assertRaises(ValueError):
                store.insert_bars(
                    server_name=SERVER, symbol=SYMBOL, timeframe="M5",
                    records=[], batch_id="b", collected_at_utc=NOW,
                )

    def test_latest_open_time_and_ranges(self):
        with MarketStore.initialize(":memory:") as store:
            self.assertIsNone(
                store.latest_open_time(server_name=SERVER, symbol=SYMBOL, timeframe=Timeframe.M5)
            )
            insert(store, [make_record(index) for index in range(10)])
            self.assertEqual(
                store.latest_open_time(server_name=SERVER, symbol=SYMBOL, timeframe=Timeframe.M5),
                BASE + 9 * 300,
            )
            window = read(store, start_server=BASE + 300, end_server=BASE + 1200)
            self.assertEqual([bar.open_time_server for bar in window], [BASE + 300, BASE + 600, BASE + 900])
            self.assertEqual(len(read(store, limit=4)), 4)

    def test_rejected_bars_are_kept_with_their_reason(self):
        with MarketStore.initialize(":memory:") as store:
            store.record_reject(
                server_name=SERVER, symbol=SYMBOL, timeframe=Timeframe.M5,
                open_time_server=BASE, reason="high below low",
                raw={"time": BASE, "high": 1.0, "low": 2.0, "odd": float("nan")},
                batch_id="b", rejected_at_utc=NOW,
            )
            rejects = store.list_rejects()
            self.assertEqual(len(rejects), 1)
            self.assertEqual(rejects[0]["reason"], "high below low")
            self.assertEqual(rejects[0]["raw"]["high"], 1.0)
            with self.assertRaises(ValueError):
                store.record_reject(
                    server_name=SERVER, symbol=SYMBOL, timeframe=Timeframe.M5,
                    open_time_server=None, reason=" ", raw={}, batch_id="b", rejected_at_utc=NOW,
                )

    def test_stored_bars_cannot_be_updated_deleted_or_replaced(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "market.sqlite3"
            with MarketStore.initialize(path) as store:
                insert(store, [make_record(0)])
                connection = store._connection
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute("UPDATE bars SET close_i = close_i + 1")
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute("DELETE FROM bars")
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        """
                        INSERT OR REPLACE INTO bars (
                            server_name, symbol, timeframe, open_time_server, open_time_utc,
                            digits, open_i, high_i, low_i, close_i, tick_volume,
                            spread_points, real_volume, batch_id, collected_at_utc
                        ) VALUES ('Test-Server', 'XAUUSD', 'M5', ?, 1, 2, 5, 6, 4, 5, 1, 1, 0, 'x', 1)
                        """,
                        (BASE,),
                    )
                self.assertEqual(read(store)[0].open_i, 387800)

    def test_data_survives_reopening(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "market.sqlite3"
            with MarketStore.initialize(path) as store:
                insert(store, [make_record(index) for index in range(3)])
            with MarketStore(path) as store:
                self.assertEqual(len(read(store)), 3)
                self.assertEqual(
                    store._connection.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal"
                )
                self.assertEqual(store._connection.execute("PRAGMA synchronous").fetchone()[0], 2)

    def test_opening_a_missing_database_does_not_create_it(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "missing.sqlite3"
            with self.assertRaises(MarketDatabaseMissingError):
                MarketStore(path)
            self.assertFalse(path.exists())
            with self.assertRaises(MarketStoreError):
                MarketStore(":memory:")

    def test_initialize_refuses_to_overwrite_an_existing_file(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "market.sqlite3"
            with MarketStore.initialize(path) as store:
                insert(store, [make_record(0)])
            with self.assertRaisesRegex(MarketStoreError, "already exists"):
                MarketStore.initialize(path)
            with MarketStore(path) as store:
                self.assertEqual(len(read(store)), 1)

    def test_a_tampered_schema_is_rejected_on_open(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "market.sqlite3"
            MarketStore.initialize(path).close()
            connection = sqlite3.connect(path)
            try:
                connection.execute("DROP TRIGGER bars_reject_delete")
                connection.commit()
            finally:
                connection.close()
            with self.assertRaises(MarketStoreError):
                MarketStore(path)

    def test_an_extra_object_or_wrong_version_is_rejected(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "extra.sqlite3"
            MarketStore.initialize(path).close()
            connection = sqlite3.connect(path)
            try:
                connection.execute("CREATE VIEW sneaky AS SELECT * FROM bars")
                connection.commit()
            finally:
                connection.close()
            with self.assertRaisesRegex(MarketStoreError, "unexpected"):
                MarketStore(path)

            other = Path(directory) / "future.sqlite3"
            MarketStore.initialize(other).close()
            connection = sqlite3.connect(other)
            try:
                connection.execute("PRAGMA user_version = 99")
                connection.commit()
            finally:
                connection.close()
            with self.assertRaisesRegex(MarketStoreError, "schema version"):
                MarketStore(other)

    def test_closed_store_rejects_use(self):
        store = MarketStore.initialize(":memory:")
        store.close()
        store.close()
        with self.assertRaises(MarketStoreError):
            insert(store, [make_record(0)])
        with self.assertRaises(MarketStoreError):
            read(store)

    def test_replace_of_record_helper_keeps_other_fields(self):
        record = make_record(3)
        self.assertEqual(replace(record, spread_points=99).open_i, record.open_i)


if __name__ == "__main__":
    unittest.main()
