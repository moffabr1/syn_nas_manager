"""
Persistent config store using SQLite.
Stores known NAS hosts, per-host credentials paths, and mount records.
"""
import sqlite3
from pathlib import Path
from typing import Optional


DB_PATH = Path.home() / ".local" / "share" / "nas_manager" / "nas_manager.db"


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    _migrate(conn)
    return conn


def _migrate(conn: sqlite3.Connection):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS hosts (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            hostname     TEXT NOT NULL,
            ip           TEXT NOT NULL UNIQUE,
            credentials  TEXT,
            -- DSM API fields (populated on first successful API probe)
            dsm_version  TEXT,          -- e.g. '7.2', '6.2.4', NULL if unknown
            dsm_major    INTEGER,        -- e.g. 7, 6  — for routing logic
            dsm_port     INTEGER DEFAULT 5000,
            dsm_https    INTEGER DEFAULT 0,  -- 1 = use HTTPS (port 5001)
            dsm_token    TEXT,           -- SynoToken cached from last auth (DSM 7+)
            added_at     DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS mounts (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            host_id     INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
            share_name  TEXT NOT NULL,
            mount_point TEXT NOT NULL,
            persistent  INTEGER NOT NULL DEFAULT 0,
            options     TEXT NOT NULL DEFAULT 'uid=1000,gid=1000,iocharset=utf8,nofail',
            added_at    DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(host_id, share_name)
        );
    """)
    # Safe migrations for existing DBs — add columns if they don't exist yet
    existing = {
        row[1] for row in conn.execute("PRAGMA table_info(hosts)")
    }
    new_cols = [
        ("dsm_version", "TEXT"),
        ("dsm_major",   "INTEGER"),
        ("dsm_port",    "INTEGER DEFAULT 5000"),
        ("dsm_https",   "INTEGER DEFAULT 0"),
        ("dsm_token",   "TEXT"),
    ]
    for col, col_type in new_cols:
        if col not in existing:
            conn.execute(f"ALTER TABLE hosts ADD COLUMN {col} {col_type}")
    conn.commit()


class NasDB:
    def __init__(self):
        self._conn = _connect()

    # ── Hosts ──────────────────────────────────────────────────────────────

    def upsert_host(self, hostname: str, ip: str, credentials: Optional[str] = None) -> int:
        cur = self._conn.execute(
            """INSERT INTO hosts (hostname, ip, credentials)
               VALUES (?, ?, ?)
               ON CONFLICT(ip) DO UPDATE SET
                   hostname    = excluded.hostname,
                   credentials = COALESCE(excluded.credentials, credentials)
               RETURNING id""",
            (hostname, ip, credentials),
        )
        row_id = cur.fetchone()["id"]
        self._conn.commit()
        return row_id

    def get_hosts(self) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM hosts ORDER BY hostname"
        ).fetchall()

    def get_host(self, host_id: int) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM hosts WHERE id = ?", (host_id,)
        ).fetchone()

    def delete_host(self, host_id: int):
        self._conn.execute("DELETE FROM hosts WHERE id = ?", (host_id,))
        self._conn.commit()

    def set_credentials(self, host_id: int, credentials_path: str):
        self._conn.execute(
            "UPDATE hosts SET credentials = ? WHERE id = ?",
            (credentials_path, host_id),
        )
        self._conn.commit()

    def set_dsm_info(self, host_id: int, version: str, port: int = 5000, https: bool = False):
        """Store detected DSM version and connection params."""
        try:
            major = int(version.split(".")[0])
        except (ValueError, IndexError):
            major = 0
        self._conn.execute(
            """UPDATE hosts SET
                   dsm_version = ?,
                   dsm_major   = ?,
                   dsm_port    = ?,
                   dsm_https   = ?
               WHERE id = ?""",
            (version, major, port, int(https), host_id),
        )
        self._conn.commit()

    def set_dsm_token(self, host_id: int, token: str):
        """Cache the SynoToken for DSM 7+ sessions."""
        self._conn.execute(
            "UPDATE hosts SET dsm_token = ? WHERE id = ?",
            (token, host_id),
        )
        self._conn.commit()

    def clear_dsm_token(self, host_id: int):
        self._conn.execute(
            "UPDATE hosts SET dsm_token = NULL WHERE id = ?", (host_id,)
        )
        self._conn.commit()

    # ── Mounts ─────────────────────────────────────────────────────────────

    def upsert_mount(self, host_id: int, share_name: str,
                     mount_point: str, persistent: bool, options: str) -> int:
        cur = self._conn.execute(
            """INSERT INTO mounts (host_id, share_name, mount_point, persistent, options)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(host_id, share_name) DO UPDATE SET
                   mount_point = excluded.mount_point,
                   persistent  = excluded.persistent,
                   options     = excluded.options
               RETURNING id""",
            (host_id, share_name, mount_point, int(persistent), options),
        )
        row_id = cur.fetchone()["id"]
        self._conn.commit()
        return row_id

    def get_mounts_for_host(self, host_id: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM mounts WHERE host_id = ? ORDER BY share_name",
            (host_id,),
        ).fetchall()

    def get_mount(self, host_id: int, share_name: str) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM mounts WHERE host_id = ? AND share_name = ?",
            (host_id, share_name),
        ).fetchone()

    def delete_mount(self, host_id: int, share_name: str):
        self._conn.execute(
            "DELETE FROM mounts WHERE host_id = ? AND share_name = ?",
            (host_id, share_name),
        )
        self._conn.commit()

    def all_mounts(self) -> list[sqlite3.Row]:
        return self._conn.execute(
            """SELECT m.*, h.hostname, h.ip, h.credentials
               FROM mounts m JOIN hosts h ON m.host_id = h.id
               ORDER BY h.hostname, m.share_name"""
        ).fetchall()
