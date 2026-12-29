"""Job history in SQLite."""

import secrets
import sqlite3
import threading
import time
from pathlib import Path

# waiting: needs a repo from the user. queued/running: active. The rest are final.
ACTIVE = ("queued", "running")

_COLUMNS = {"repo", "state", "detail"}


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock, self._db:
            self._db.execute(
                """CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, task TEXT NOT NULL, repo TEXT,
                    state TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
                    created REAL NOT NULL, updated REAL NOT NULL)"""
            )
            self._db.execute(
                "UPDATE jobs SET state='failed', detail='server restarted' "
                "WHERE state IN ('queued','running')"
            )

    def create(self, task: str, state: str, repo: str | None = None) -> str:
        job_id = secrets.token_hex(4)
        now = time.time()
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO jobs (id, task, repo, state, created, updated) "
                "VALUES (?,?,?,?,?,?)",
                (job_id, task, repo, state, now, now),
            )
        return job_id

    def update(self, job_id: str, **fields: str) -> None:
        assert set(fields) <= _COLUMNS
        sets = ", ".join(f"{k}=?" for k in fields)
        with self._lock, self._db:
            self._db.execute(
                f"UPDATE jobs SET {sets}, updated=? WHERE id=?",
                (*fields.values(), time.time(), job_id),
            )

    def claim_waiting(self, job_id: str, repo: str) -> bool:
        """Move waiting -> queued once, even if the request is sent twice."""
        with self._lock, self._db:
            cur = self._db.execute(
                "UPDATE jobs SET state='queued', repo=?, updated=? "
                "WHERE id=? AND state='waiting'",
                (repo, time.time(), job_id),
            )
            return cur.rowcount == 1

    def get(self, job_id: str) -> sqlite3.Row | None:
        with self._lock:
            return self._db.execute(
                "SELECT * FROM jobs WHERE id=?", (job_id,)
            ).fetchone()

    def active(self) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(
                "SELECT * FROM jobs WHERE state IN ('queued','running') ORDER BY created"
            ).fetchall()

    def last_finished(self) -> sqlite3.Row | None:
        with self._lock:
            return self._db.execute(
                "SELECT * FROM jobs WHERE state IN ('done','failed') "
                "ORDER BY updated DESC LIMIT 1"
            ).fetchone()

    def close(self) -> None:
        with self._lock:
            self._db.close()
