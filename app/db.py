"""SQLite storage: the schema, safe access from many threads, and automatic upgrades of old files.

- **One connection per thread.** Each phone's request runs in its own thread. Sharing one connection between
  threads mixed up their results: with 40 simulated phones, only 25 students were marked present
  (docs/LOAD_TEST.md). `Database` looks like a connection (`execute`), so the services did not change.
- **Automatic upgrades.** The file remembers its schema version (PRAGMA user_version). An older file is copied
  to a .bak file and then upgraded in one transaction: either everything succeeds or nothing changes (D-26).

See docs/SRS.md §3 for the domain model.
"""
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from .migrations import SCHEMA_VERSION, stored_version, upgrade

BUSY_TIMEOUT_S = 15  # how long a write waits for another phone's write to finish


class Database:
    """Used like a sqlite3 connection, but every thread gets its own one."""

    def __init__(self, path: str):
        self.path = path
        self.memory = path == ":memory:"
        # WAL lets phones read while another phone writes. It needs a real local disk; on a network disk
        # (e.g. PythonAnywhere) set SQLITE_JOURNAL=DELETE.
        self.journal = os.environ.get("SQLITE_JOURNAL", "WAL").upper()
        if self.journal not in ("WAL", "DELETE", "TRUNCATE"):
            raise ValueError("SQLITE_JOURNAL must be WAL, DELETE or TRUNCATE")
        self._local = threading.local()
        self._shared = self._open() if self.memory else None  # an in-memory database is its connection (tests)

    def _open(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=BUSY_TIMEOUT_S, check_same_thread=False, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        if not self.memory:
            conn.execute(f"PRAGMA journal_mode = {self.journal}")
            conn.execute("PRAGMA synchronous = " + ("NORMAL" if self.journal == "WAL" else "FULL"))
        return conn

    @property
    def connection(self) -> sqlite3.Connection:
        if self._shared is not None:
            return self._shared
        if getattr(self._local, "conn", None) is None:
            self._local.conn = self._open()
        return self._local.conn

    def execute(self, sql: str, params=()) -> sqlite3.Cursor:
        return self.connection.execute(sql, params)

    def has_room(self, size: int) -> bool:
        """Uploaded files are kept in the database. MAX_DB_MB keeps them from filling a small cloud disk."""
        limit = int(os.environ.get("MAX_DB_MB") or 0) * 1024 * 1024
        pragma = lambda name: self.execute(f"PRAGMA {name}").fetchone()[0]
        return not limit or (pragma("page_count") - pragma("freelist_count")) * pragma("page_size") + size < limit

    @contextmanager
    def transaction(self):
        """Several statements that must succeed or fail together."""
        self.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.execute("ROLLBACK")
            raise
        self.execute("COMMIT")

    def close(self) -> None:
        """Close this thread's connection."""
        self.connection.close()
        self._local.conn = None


def _backup(db: Database, version: int) -> Path:
    """A full copy next to the original, made before anything is changed."""
    stem = Path(db.path)
    target = stem.with_name(f"{stem.stem}.v{version}-{time.strftime('%Y%m%d-%H%M%S')}.bak")
    copy = sqlite3.connect(target)
    try:
        db.connection.backup(copy)
    finally:
        copy.close()
    return target


def connect(path: str) -> Database:
    """Open the database (":memory:" works for tests); create it, or upgrade it from an older version."""
    db = Database(path)
    version = stored_version(db.connection)
    if version > SCHEMA_VERSION:
        raise RuntimeError(f"{path} was created by a newer version of the app (schema {version}, this app knows "
                           f"{SCHEMA_VERSION}). Update the app, or use another file.")
    if version < SCHEMA_VERSION:
        if version and not db.memory:
            print(f"  Upgrading {path} from schema {version} to {SCHEMA_VERSION}; the original is kept as "
                  f"{_backup(db, version)}")
        upgrade(db.connection)
    return db
