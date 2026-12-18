"""SQLite persistence helpers for the AgentCheck platform backend."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

_MIGRATIONS: tuple[tuple[str, str, str], ...] = (
    ("targets", "description", "TEXT NOT NULL DEFAULT ''"),
    ("targets", "control_url", "TEXT"),
    ("targets", "mock", "INTEGER NOT NULL DEFAULT 0"),
    ("campaigns", "target_mode", "TEXT NOT NULL DEFAULT 'mock'"),
    ("campaigns", "repair_mode", "TEXT NOT NULL DEFAULT 'disabled'"),
    ("campaigns", "mock", "INTEGER NOT NULL DEFAULT 0"),
    ("campaigns", "base_url", "TEXT NOT NULL DEFAULT ''"),
    ("campaigns", "time_budget_s", "INTEGER NOT NULL DEFAULT 120"),
    ("campaigns", "max_parallel", "INTEGER NOT NULL DEFAULT 3"),
)


def _ensure_columns(connection: sqlite3.Connection) -> None:
    for table, column, definition in _MIGRATIONS:
        rows = connection.execute(f"PRAGMA table_info({table})").fetchall()
        existing = {row[1] for row in rows}
        if existing and column not in existing:
            connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def apply_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    _ensure_columns(connection)
    connection.commit()


def connect_memory() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    connection.row_factory = sqlite3.Row
    apply_schema(connection)
    return connection


def connect_db(db_path: str) -> sqlite3.Connection:
    if db_path == ":memory:":
        return connect_memory()
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode = WAL")
    apply_schema(connection)
    return connection
