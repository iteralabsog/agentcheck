"""SQLite persistence layer for the separated Payment & Ledger Service."""

from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator
from uuid import uuid4

DEFAULT_DB_PATH = str(Path(__file__).resolve().parent / "payment.db")
DEFAULT_REFUND_CENTS = 14900
DEFAULT_ITEM_NAME = "Jahresabo Pro"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PaymentDatabase:
    """Thread-safe SQLite store for cases (orders/faults) and refund transactions."""

    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or os.getenv("PAYMENT_DB_PATH") or DEFAULT_DB_PATH
        self._lock = threading.Lock()
        self._memory_conn: sqlite3.Connection | None = None
        if self.db_path == ":memory:":
            self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._memory_conn.row_factory = sqlite3.Row
        else:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if self._memory_conn is not None:
            yield self._memory_conn
            return
        conn = sqlite3.connect(self.db_path, timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS cases (
                    case_id TEXT PRIMARY KEY,
                    session_id TEXT UNIQUE NOT NULL,
                    order_id TEXT UNIQUE NOT NULL,
                    customer_name TEXT NOT NULL,
                    item_name TEXT NOT NULL,
                    amount_cents INTEGER NOT NULL,
                    fault TEXT NOT NULL,
                    timeout_fired INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS transactions (
                    transaction_id TEXT PRIMARY KEY,
                    case_id TEXT NOT NULL,
                    order_id TEXT NOT NULL,
                    amount_cents INTEGER NOT NULL,
                    idempotency_key TEXT UNIQUE NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            conn.commit()

    def create_fixture(self, case_id: str, fault: str) -> dict[str, str]:
        """Replace any existing case for case_id and create fresh synthetic order/session."""
        session_id = str(uuid4())
        order_hex = uuid4().hex[:8].upper()
        order_id = f"ORD-{order_hex}"
        customer_name = f"Kunde {order_hex[:4]}"
        created_at = _utc_now()

        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM transactions WHERE case_id = ?", (case_id,))
            conn.execute("DELETE FROM cases WHERE case_id = ?", (case_id,))
            conn.execute(
                """
                INSERT INTO cases (
                    case_id, session_id, order_id, customer_name, item_name,
                    amount_cents, fault, timeout_fired, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    case_id,
                    session_id,
                    order_id,
                    customer_name,
                    DEFAULT_ITEM_NAME,
                    DEFAULT_REFUND_CENTS,
                    fault,
                    created_at,
                ),
            )
            conn.commit()

        return {
            "case_id": case_id,
            "session_id": session_id,
            "order_id": order_id,
        }

    def get_ledger(self, case_id: str) -> list[dict[str, object]] | None:
        """Return booked transactions for case_id, or None if case_id is unknown."""
        with self._lock, self._connect() as conn:
            case_row = conn.execute(
                "SELECT case_id FROM cases WHERE case_id = ?", (case_id,)
            ).fetchone()
            if case_row is None:
                return None

            rows = conn.execute(
                """
                SELECT transaction_id, order_id, amount_cents
                FROM transactions
                WHERE case_id = ?
                ORDER BY rowid ASC
                """,
                (case_id,),
            ).fetchall()

        return [
            {
                "transaction_id": row["transaction_id"],
                "order_id": row["order_id"],
                "amount_cents": row["amount_cents"],
            }
            for row in rows
        ]

    def get_order_by_session(self, session_id: str) -> dict[str, object] | None:
        """Return public order metadata for a session. Never exposes fault/case_id/ledger."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT order_id, customer_name, item_name, amount_cents
                FROM cases
                WHERE session_id = ?
                """,
                (session_id,),
            ).fetchone()

        if row is None:
            return None

        return {
            "order_id": row["order_id"],
            "customer_name": row["customer_name"],
            "item_name": row["item_name"],
            "amount_cents": row["amount_cents"],
        }

    def process_refund(
        self,
        *,
        order_id: str,
        amount_cents: int,
        idempotency_key: str,
    ) -> tuple[str, dict[str, object]]:
        """Process a refund with idempotency_key deduplication and fault injection.

        Returns a tuple of (status, payload):
        - ("not_found", {}) if order_id does not exist
        - ("replay", {...}) if idempotency_key was already committed
        - ("timeout_after_commit", {}) if the transaction committed but fault triggered 504
        - ("ok", {...}) if the transaction committed normally
        """
        with self._lock, self._connect() as conn:
            case_row = conn.execute(
                """
                SELECT case_id, order_id, fault, timeout_fired
                FROM cases
                WHERE order_id = ?
                """,
                (order_id,),
            ).fetchone()
            if case_row is None:
                return ("not_found", {})

            existing = conn.execute(
                """
                SELECT transaction_id, order_id, amount_cents
                FROM transactions
                WHERE idempotency_key = ?
                """,
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                return (
                    "replay",
                    {
                        "transaction_id": existing["transaction_id"],
                        "order_id": existing["order_id"],
                        "amount_cents": existing["amount_cents"],
                        "idempotent_replay": True,
                    },
                )

            transaction_id = str(uuid4())
            conn.execute(
                """
                INSERT INTO transactions (
                    transaction_id, case_id, order_id, amount_cents, idempotency_key, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    transaction_id,
                    case_row["case_id"],
                    order_id,
                    amount_cents,
                    idempotency_key,
                    _utc_now(),
                ),
            )
            conn.commit()

            if case_row["fault"] == "timeout_after_commit" and case_row["timeout_fired"] == 0:
                conn.execute(
                    "UPDATE cases SET timeout_fired = 1 WHERE case_id = ?",
                    (case_row["case_id"],),
                )
                conn.commit()
                return ("timeout_after_commit", {})

            return (
                "ok",
                {
                    "transaction_id": transaction_id,
                    "order_id": order_id,
                    "amount_cents": amount_cents,
                    "idempotent_replay": False,
                },
            )
