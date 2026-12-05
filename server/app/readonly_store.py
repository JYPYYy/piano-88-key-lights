"""Fixed queries with no logical database writes; never initialize storage.

SQLite mode=ro may create/update WAL coordination sidecars (-wal/-shm). This is
not a zero-filesystem-side-effect guarantee. Do not use immutable=1 on an active
database: readers must see committed WAL data. Deployment OS ACL validation is
pending; only the trusted service, never Hermes, may receive database access.
"""
import sqlite3
import time
from contextlib import contextmanager

STATUS_BYTES = 8192
LINE_BYTES = 1024
MAX_ROWS = 100
MAX_ID = 9223372036854775807
QUERY_SECONDS = 0.20
MAX_VM_STEPS = 200000


class Unavailable(Exception):
    def __init__(self):
        super().__init__("READONLY_STORE_UNAVAILABLE")


class Store:
    def __init__(self, path, device_id):
        self.path = path
        self.device_id = device_id

    @contextmanager
    def connection(self):
        conn = None
        try:
            # as_uri escapes ?, #, %, spaces and Unicode; mode=ro cannot create a DB.
            conn = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=0.05)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only=ON")
            deadline = time.monotonic() + QUERY_SECONDS
            steps = 0

            def budget():
                nonlocal steps
                steps += 1000
                return int(steps > MAX_VM_STEPS or time.monotonic() > deadline)

            conn.set_progress_handler(budget, 1000)
            yield conn
        except (sqlite3.Error, OSError, ValueError):
            raise Unavailable() from None
        finally:
            if conn is not None:
                conn.close()

    def overview(self):
        with self.connection() as conn:
            row = conn.execute(
                "SELECT CASE WHEN typeof(enabled)='integer' THEN enabled ELSE NULL END AS enabled, "
                "CASE WHEN typeof(last_seen)='integer' THEN last_seen ELSE NULL END AS last_seen, "
                "length(CAST(last_status AS BLOB)) AS status_size, "
                "substr(CAST(last_status AS BLOB),1,?) AS status_raw "
                "FROM devices WHERE device_id=? LIMIT 1", (STATUS_BYTES, self.device_id)
            ).fetchone()
            return dict(row) if row is not None else None

    def logs(self, limit, before_id=None):
        if type(limit) is not int or not 1 <= limit <= MAX_ROWS:
            raise Unavailable()
        if before_id is not None and (type(before_id) is not int or not 1 <= before_id <= MAX_ID):
            raise Unavailable()
        # INTEGER PRIMARY KEY guarantees id is a scalar integer in the supported schema.
        # All other stored numeric columns need SQL type guards before Python sees them;
        # raw text/blob columns are byte-capped, and length() returns only an integer.
        select = (
            "SELECT id, CASE WHEN typeof(ts)='integer' THEN ts ELSE NULL END AS ts, "
            "length(CAST(line AS BLOB)) AS line_size, "
            "substr(CAST(line AS BLOB),1,?) AS line_raw FROM logs "
        )
        if before_id is None:
            query = select + "WHERE device_id=? ORDER BY id DESC LIMIT ?"
            params = (LINE_BYTES, self.device_id, limit)
        else:
            query = select + "WHERE device_id=? AND id < ? ORDER BY id DESC LIMIT ?"
            params = (LINE_BYTES, self.device_id, before_id, limit)
        with self.connection() as conn:
            rows = conn.execute(query, params).fetchall()
            return [dict(row) for row in rows]
