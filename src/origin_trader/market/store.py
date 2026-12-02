"""Market database: closed bars, rejected bars and detected revisions.

This is a separate SQLite file from the application event store. Bars are
keyed by their natural identity (server, symbol, timeframe, server open time),
so re-running a collection can never create duplicates. Existing bars are never
overwritten: a re-fetched bar that differs from the stored one is recorded as a
revision and the original is kept.

SQLite triggers here guard against accidental code changes. They are not a
tamper-proof boundary.
"""

import json
import os
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from origin_trader.market.adapter import Timeframe
from origin_trader.market.records import BarRecord, unscale_price

SCHEMA_VERSION = 1


class MarketStoreError(RuntimeError):
    """Raised when the market database cannot operate safely."""


class MarketDatabaseMissingError(MarketStoreError):
    """Raised when an expected market database file does not exist."""


_TIMEFRAME_NAMES = ", ".join(f"'{timeframe.name}'" for timeframe in Timeframe)

_TABLE_SQL = {
    "bars": f"""
        CREATE TABLE bars (
            server_name TEXT NOT NULL CHECK(length(trim(server_name)) > 0),
            symbol TEXT NOT NULL CHECK(length(trim(symbol)) > 0),
            timeframe TEXT NOT NULL CHECK(timeframe IN ({_TIMEFRAME_NAMES})),
            open_time_server INTEGER NOT NULL CHECK(open_time_server > 0),
            open_time_utc INTEGER NOT NULL CHECK(open_time_utc > 0),
            digits INTEGER NOT NULL CHECK(digits BETWEEN 0 AND 8),
            open_i INTEGER NOT NULL CHECK(open_i > 0),
            high_i INTEGER NOT NULL CHECK(high_i > 0),
            low_i INTEGER NOT NULL CHECK(low_i > 0),
            close_i INTEGER NOT NULL CHECK(close_i > 0),
            tick_volume INTEGER NOT NULL CHECK(tick_volume >= 0),
            spread_points INTEGER NOT NULL CHECK(spread_points >= 0),
            real_volume INTEGER NOT NULL CHECK(real_volume >= 0),
            batch_id TEXT NOT NULL CHECK(length(batch_id) > 0),
            collected_at_utc INTEGER NOT NULL CHECK(collected_at_utc > 0),
            CHECK(
                high_i >= low_i AND high_i >= open_i AND high_i >= close_i
                AND low_i <= open_i AND low_i <= close_i
            ),
            PRIMARY KEY (server_name, symbol, timeframe, open_time_server)
        ) WITHOUT ROWID
    """,
    "bar_rejects": """
        CREATE TABLE bar_rejects (
            reject_id INTEGER PRIMARY KEY,
            server_name TEXT NOT NULL,
            symbol TEXT NOT NULL,
            timeframe TEXT NOT NULL,
            open_time_server INTEGER,
            reason TEXT NOT NULL CHECK(length(trim(reason)) > 0),
            raw_json TEXT NOT NULL,
            batch_id TEXT NOT NULL,
            rejected_at_utc INTEGER NOT NULL
        )
    """,
    "bar_revisions": """
        CREATE TABLE bar_revisions (
            revision_id INTEGER PRIMARY KEY,
            server_name TEXT NOT NULL,
            symbol TEXT NOT NULL,
            timeframe TEXT NOT NULL,
            open_time_server INTEGER NOT NULL,
            stored_json TEXT NOT NULL,
            seen_json TEXT NOT NULL,
            batch_id TEXT NOT NULL,
            detected_at_utc INTEGER NOT NULL
        )
    """,
}


def _trigger_sql(table: str, action: str) -> str:
    return f"""
        CREATE TRIGGER {table}_reject_{action.lower()}
        BEFORE {action} ON {table}
        BEGIN
            SELECT RAISE(ABORT, '{table} is append-only');
        END
    """


_TRIGGER_SQL = {
    f"{table}_reject_{action.lower()}": _trigger_sql(table, action)
    for table in _TABLE_SQL
    for action in ("UPDATE", "DELETE")
}

_EXPECTED_OBJECTS = {
    **{("table", name): sql for name, sql in _TABLE_SQL.items()},
    **{("trigger", name): sql for name, sql in _TRIGGER_SQL.items()},
}

_VALUE_COLUMNS = (
    "open_time_utc",
    "digits",
    "open_i",
    "high_i",
    "low_i",
    "close_i",
    "tick_volume",
    "spread_points",
    "real_volume",
)


def _normalize(sql: str) -> str:
    return "".join(sql.lower().split()).rstrip(";")


@dataclass(frozen=True, slots=True)
class StoredBar:
    server_name: str
    symbol: str
    timeframe: str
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
    batch_id: str
    collected_at_utc: int

    @property
    def open(self) -> float:
        return unscale_price(self.open_i, self.digits)

    @property
    def high(self) -> float:
        return unscale_price(self.high_i, self.digits)

    @property
    def low(self) -> float:
        return unscale_price(self.low_i, self.digits)

    @property
    def close(self) -> float:
        return unscale_price(self.close_i, self.digits)


@dataclass(frozen=True, slots=True)
class InsertResult:
    inserted: int
    identical: int
    revisions: int


def _require_text(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string.")
    return value


def _require_epoch(value: object, name: str) -> int:
    if type(value) is not int or value <= 0:
        raise ValueError(f"{name} must be a positive integer of epoch seconds.")
    return value


class MarketStore:
    """Bar storage with idempotent, append-only inserts."""

    def __init__(self, database_path: str | Path):
        raw_path = str(database_path)
        if not raw_path.strip():
            raise ValueError("Database path cannot be empty.")
        if raw_path == ":memory:":
            raise MarketStoreError(
                "In-memory databases must be created with MarketStore.initialize(':memory:')."
            )
        try:
            path = Path(raw_path).resolve()
            path.stat()
        except FileNotFoundError as exc:
            raise MarketDatabaseMissingError(
                f"Expected market database does not exist: {Path(raw_path)}"
            ) from exc
        except OSError as exc:
            raise MarketStoreError(
                f"Could not inspect market database path: {Path(raw_path)}"
            ) from exc
        self._closed = False
        self._connection = self._connect_existing(path)
        try:
            self._configure()
            self._verify_schema()
        except BaseException:
            self._connection.close()
            self._closed = True
            raise

    @classmethod
    def initialize(cls, database_path: str | Path) -> "MarketStore":
        """Create a new market database. An existing file is never overwritten."""

        raw_path = str(database_path)
        if not raw_path.strip():
            raise ValueError("Database path cannot be empty.")
        store = cls.__new__(cls)
        store._closed = False
        if raw_path == ":memory:":
            store._connection = sqlite3.connect(":memory:", isolation_level=None)
        else:
            path = Path(raw_path)
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path = path.resolve()
                descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
                os.close(descriptor)
            except FileExistsError as exc:
                raise MarketStoreError(
                    f"Market database already exists; refusing to overwrite: {path}"
                ) from exc
            except OSError as exc:
                raise MarketStoreError(f"Could not create market database: {path}") from exc
            store._connection = cls._connect_existing(path)
        try:
            store._configure(allow_wal_transition=raw_path != ":memory:")
            store._create_schema()
            return store
        except BaseException:
            store._connection.close()
            store._closed = True
            raise

    @staticmethod
    def _connect_existing(path: Path) -> sqlite3.Connection:
        return sqlite3.connect(
            f"{path.as_uri()}?mode=rw", uri=True, timeout=5.0, isolation_level=None
        )

    def _configure(self, allow_wal_transition: bool = False) -> None:
        connection = self._connection
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA recursive_triggers = ON")
        is_file = connection.execute("PRAGMA database_list").fetchone()["file"] != ""
        if is_file:
            mode = str(connection.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            if mode != "wal":
                if not allow_wal_transition and mode != "delete":
                    raise MarketStoreError(f"Unexpected journal mode {mode!r}; expected 'wal'.")
                mode = str(
                    connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
                ).lower()
                if mode != "wal":
                    raise MarketStoreError("Could not enable WAL mode.")
            connection.execute("PRAGMA synchronous = FULL")
            if connection.execute("PRAGMA synchronous").fetchone()[0] != 2:
                raise MarketStoreError("Could not set synchronous=FULL.")
        if connection.execute("PRAGMA recursive_triggers").fetchone()[0] != 1:
            raise MarketStoreError("Could not enable recursive triggers.")

    def _create_schema(self) -> None:
        connection = self._connection
        connection.execute("BEGIN IMMEDIATE")
        try:
            existing = connection.execute(
                "SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
            ).fetchall()
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if existing or version != 0:
                raise MarketStoreError("Database is not empty; refusing initialization.")
            for sql in _TABLE_SQL.values():
                connection.execute(sql)
            for sql in _TRIGGER_SQL.values():
                connection.execute(sql)
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            connection.commit()
        except BaseException:
            if connection.in_transaction:
                connection.rollback()
            raise
        self._verify_schema()

    def _verify_schema(self) -> None:
        connection = self._connection
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA_VERSION:
            raise MarketStoreError(
                f"Unsupported market database schema version {version}; expected {SCHEMA_VERSION}."
            )
        rows = connection.execute(
            "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
        ).fetchall()
        actual = {(row["type"], row["name"]): row["sql"] for row in rows}
        if set(actual) != set(_EXPECTED_OBJECTS):
            missing = sorted(set(_EXPECTED_OBJECTS) - set(actual))
            unexpected = sorted(set(actual) - set(_EXPECTED_OBJECTS))
            raise MarketStoreError(
                f"Market database objects are invalid: missing {missing}; unexpected {unexpected}."
            )
        for key, expected_sql in _EXPECTED_OBJECTS.items():
            if _normalize(actual[key]) != _normalize(expected_sql):
                raise MarketStoreError(f"Market database definition is invalid: {key[1]}.")

    def _ensure_open(self) -> None:
        if self._closed:
            raise MarketStoreError("Market store is closed.")

    @staticmethod
    def _timeframe_name(timeframe: Timeframe) -> str:
        if not isinstance(timeframe, Timeframe):
            raise ValueError("timeframe must be a Timeframe.")
        return timeframe.name

    def insert_bars(
        self,
        *,
        server_name: str,
        symbol: str,
        timeframe: Timeframe,
        records: Sequence[BarRecord],
        batch_id: str,
        collected_at_utc: int,
    ) -> InsertResult:
        """Store bars atomically. Safe to repeat: identical bars are skipped."""

        self._ensure_open()
        _require_text(server_name, "server_name")
        _require_text(symbol, "symbol")
        _require_text(batch_id, "batch_id")
        _require_epoch(collected_at_utc, "collected_at_utc")
        timeframe_name = self._timeframe_name(timeframe)

        inserted = identical = revisions = 0
        connection = self._connection
        try:
            connection.execute("BEGIN IMMEDIATE")
            for record in records:
                cursor = connection.execute(
                    """
                    INSERT INTO bars (
                        server_name, symbol, timeframe, open_time_server, open_time_utc,
                        digits, open_i, high_i, low_i, close_i, tick_volume,
                        spread_points, real_volume, batch_id, collected_at_utc
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT DO NOTHING
                    """,
                    (
                        server_name, symbol, timeframe_name, record.open_time_server,
                        record.open_time_utc, record.digits, record.open_i, record.high_i,
                        record.low_i, record.close_i, record.tick_volume,
                        record.spread_points, record.real_volume, batch_id, collected_at_utc,
                    ),
                )
                if cursor.rowcount == 1:
                    inserted += 1
                    continue
                stored = connection.execute(
                    f"SELECT {', '.join(_VALUE_COLUMNS)} FROM bars "
                    "WHERE server_name = ? AND symbol = ? AND timeframe = ? "
                    "AND open_time_server = ?",
                    (server_name, symbol, timeframe_name, record.open_time_server),
                ).fetchone()
                if stored is None:
                    raise MarketStoreError("Bar insert was ignored but no stored bar exists.")
                stored_values = {column: stored[column] for column in _VALUE_COLUMNS}
                seen_values = {column: getattr(record, column) for column in _VALUE_COLUMNS}
                if stored_values == seen_values:
                    identical += 1
                    continue
                connection.execute(
                    """
                    INSERT INTO bar_revisions (
                        server_name, symbol, timeframe, open_time_server,
                        stored_json, seen_json, batch_id, detected_at_utc
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        server_name, symbol, timeframe_name, record.open_time_server,
                        json.dumps(stored_values, sort_keys=True),
                        json.dumps(seen_values, sort_keys=True),
                        batch_id, collected_at_utc,
                    ),
                )
                revisions += 1
            connection.commit()
        except sqlite3.Error as exc:
            self._rollback()
            raise MarketStoreError(f"Could not store bars: {exc}") from exc
        except BaseException:
            self._rollback()
            raise
        return InsertResult(inserted=inserted, identical=identical, revisions=revisions)

    def _rollback(self) -> None:
        try:
            if self._connection.in_transaction:
                self._connection.rollback()
        except sqlite3.Error:
            pass

    def record_reject(
        self,
        *,
        server_name: str,
        symbol: str,
        timeframe: Timeframe,
        open_time_server: int | None,
        reason: str,
        raw: Mapping[str, object],
        batch_id: str,
        rejected_at_utc: int,
    ) -> None:
        """Keep a rejected bar and the reason, so nothing disappears silently."""

        self._ensure_open()
        _require_text(server_name, "server_name")
        _require_text(symbol, "symbol")
        _require_text(reason, "reason")
        _require_text(batch_id, "batch_id")
        _require_epoch(rejected_at_utc, "rejected_at_utc")
        timeframe_name = self._timeframe_name(timeframe)
        try:
            payload = json.dumps(dict(raw), sort_keys=True, default=repr, allow_nan=True)
            self._connection.execute(
                """
                INSERT INTO bar_rejects (
                    server_name, symbol, timeframe, open_time_server,
                    reason, raw_json, batch_id, rejected_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (server_name, symbol, timeframe_name, open_time_server,
                 reason, payload, batch_id, rejected_at_utc),
            )
        except sqlite3.Error as exc:
            raise MarketStoreError(f"Could not record rejected bar: {exc}") from exc

    def latest_open_time(
        self, *, server_name: str, symbol: str, timeframe: Timeframe
    ) -> int | None:
        """Raw server open time of the newest stored bar, or None if there is none."""

        self._ensure_open()
        row = self._connection.execute(
            "SELECT MAX(open_time_server) AS latest FROM bars "
            "WHERE server_name = ? AND symbol = ? AND timeframe = ?",
            (server_name, symbol, self._timeframe_name(timeframe)),
        ).fetchone()
        return None if row["latest"] is None else int(row["latest"])

    def count_bars(self, *, server_name: str, symbol: str, timeframe: Timeframe) -> int:
        self._ensure_open()
        row = self._connection.execute(
            "SELECT COUNT(*) AS total FROM bars "
            "WHERE server_name = ? AND symbol = ? AND timeframe = ?",
            (server_name, symbol, self._timeframe_name(timeframe)),
        ).fetchone()
        return int(row["total"])

    def read_bars(
        self,
        *,
        server_name: str,
        symbol: str,
        timeframe: Timeframe,
        start_server: int | None = None,
        end_server: int | None = None,
        limit: int = 10000,
    ) -> list[StoredBar]:
        """Read bars in chronological order. Range is start <= open time < end."""

        self._ensure_open()
        if type(limit) is not int or limit < 1:
            raise ValueError("limit must be a positive integer.")
        clauses = ["server_name = ?", "symbol = ?", "timeframe = ?"]
        arguments: list[object] = [server_name, symbol, self._timeframe_name(timeframe)]
        if start_server is not None:
            clauses.append("open_time_server >= ?")
            arguments.append(_require_epoch(start_server, "start_server"))
        if end_server is not None:
            clauses.append("open_time_server < ?")
            arguments.append(_require_epoch(end_server, "end_server"))
        arguments.append(limit)
        rows = self._connection.execute(
            "SELECT server_name, symbol, timeframe, open_time_server, open_time_utc, "
            "digits, open_i, high_i, low_i, close_i, tick_volume, spread_points, "
            "real_volume, batch_id, collected_at_utc FROM bars WHERE "
            + " AND ".join(clauses)
            + " ORDER BY open_time_server ASC LIMIT ?",
            arguments,
        ).fetchall()
        return [StoredBar(**{key: row[key] for key in row.keys()}) for row in rows]

    def list_revisions(self, limit: int = 100) -> list[dict[str, object]]:
        self._ensure_open()
        rows = self._connection.execute(
            "SELECT * FROM bar_revisions ORDER BY revision_id ASC LIMIT ?", (limit,)
        ).fetchall()
        return [
            {
                **{key: row[key] for key in row.keys() if not key.endswith("_json")},
                "stored": json.loads(row["stored_json"]),
                "seen": json.loads(row["seen_json"]),
            }
            for row in rows
        ]

    def list_rejects(self, limit: int = 100) -> list[dict[str, object]]:
        self._ensure_open()
        rows = self._connection.execute(
            "SELECT * FROM bar_rejects ORDER BY reject_id ASC LIMIT ?", (limit,)
        ).fetchall()
        return [
            {
                **{key: row[key] for key in row.keys() if key != "raw_json"},
                "raw": json.loads(row["raw_json"]),
            }
            for row in rows
        ]

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._connection.close()

    def __enter__(self) -> "MarketStore":
        self._ensure_open()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

