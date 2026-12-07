"""SQLite WAL journal and workload-scoped lease store."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from verimlops.contracts.actions import ActionExecutionRecord, ExecutionRequest
from verimlops.contracts.common import fingerprint


class JournalConflictError(RuntimeError):
    pass


class LeaseUnavailableError(RuntimeError):
    pass


class SQLiteJournal:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("PRAGMA busy_timeout=5000")
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS actions (
                    idempotency_key TEXT PRIMARY KEY,
                    request_digest TEXT NOT NULL,
                    request_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    execution_json TEXT,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS leases (
                    resource_key TEXT PRIMARY KEY,
                    holder TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );
                """
            )

    def record_intent(self, request: ExecutionRequest) -> bool:
        key = request.proposal.idempotency_key
        digest = fingerprint(request)
        now = datetime.now(UTC).isoformat()
        with self._connection() as connection:
            existing = connection.execute(
                "SELECT request_digest FROM actions WHERE idempotency_key = ?", (key,)
            ).fetchone()
            if existing is not None:
                if existing["request_digest"] != digest:
                    raise JournalConflictError("Idempotency key reused for another request")
                return False
            connection.execute(
                "INSERT INTO actions VALUES (?, ?, ?, 'INTENT', NULL, ?)",
                (key, digest, request.model_dump_json(), now),
            )
        return True

    def finish(self, key: str, execution: ActionExecutionRecord) -> None:
        with self._connection() as connection:
            changed = connection.execute(
                "UPDATE actions SET status = 'FINISHED', execution_json = ?, updated_at = ? "
                "WHERE idempotency_key = ?",
                (execution.model_dump_json(), datetime.now(UTC).isoformat(), key),
            ).rowcount
            if changed != 1:
                raise KeyError(f"Unknown action intent: {key}")

    def execution(self, key: str) -> ActionExecutionRecord | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT execution_json FROM actions WHERE idempotency_key = ?", (key,)
            ).fetchone()
        if row is None or row["execution_json"] is None:
            return None
        return ActionExecutionRecord.model_validate_json(row["execution_json"])

    def acquire_lease(
        self, resource_key: str, holder: str, *, now: datetime, ttl_seconds: int = 60
    ) -> bool:
        expires = now + timedelta(seconds=ttl_seconds)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT holder, expires_at FROM leases WHERE resource_key = ?", (resource_key,)
            ).fetchone()
            if row is not None:
                old_expiry = datetime.fromisoformat(row["expires_at"])
                if old_expiry > now and row["holder"] != holder:
                    return False
            connection.execute(
                "INSERT INTO leases(resource_key, holder, expires_at) VALUES (?, ?, ?) "
                "ON CONFLICT(resource_key) DO UPDATE SET holder=excluded.holder, "
                "expires_at=excluded.expires_at",
                (resource_key, holder, expires.isoformat()),
            )
        return True

    def release_lease(self, resource_key: str, holder: str) -> None:
        with self._connection() as connection:
            connection.execute(
                "DELETE FROM leases WHERE resource_key = ? AND holder = ?", (resource_key, holder)
            )

    @contextmanager
    def lease(
        self, resource_key: str, holder: str, *, now: datetime, ttl_seconds: int = 60
    ) -> Iterator[None]:
        if not self.acquire_lease(resource_key, holder, now=now, ttl_seconds=ttl_seconds):
            raise LeaseUnavailableError(resource_key)
        try:
            yield
        finally:
            self.release_lease(resource_key, holder)
