import os
import sqlite3
import time
from pathlib import Path

DB_PATH = Path(os.getenv("WARDEN_DB") or Path(__file__).resolve().parent.parent / "data" / "warden.db")


class Database:
    def __init__(self, path: Path = DB_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS warnings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                mod_id INTEGER NOT NULL,
                reason TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )
            """
        )
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(warnings)")}
        if "severe" not in cols:
            self.conn.execute("ALTER TABLE warnings ADD COLUMN severe INTEGER NOT NULL DEFAULT 0")
        self.conn.commit()

    def add_warning(self, guild_id: int, user_id: int, mod_id: int, reason: str, severe: bool = False) -> int:
        cur = self.conn.execute(
            "INSERT INTO warnings (guild_id, user_id, mod_id, reason, created_at, severe) VALUES (?, ?, ?, ?, ?, ?)",
            (guild_id, user_id, mod_id, reason, int(time.time()), int(severe)),
        )
        self.conn.commit()
        return cur.lastrowid

    def get_warnings(self, guild_id: int, user_id: int, expire_days: int = 0) -> list:
        query = "SELECT * FROM warnings WHERE guild_id = ? AND user_id = ?"
        params = [guild_id, user_id]
        if expire_days and expire_days > 0:
            query += " AND created_at >= ?"
            params.append(int(time.time()) - expire_days * 86400)
        query += " ORDER BY created_at ASC"
        return [dict(r) for r in self.conn.execute(query, params).fetchall()]

    def delete_warning(self, guild_id: int, warn_id: int) -> bool:
        cur = self.conn.execute("DELETE FROM warnings WHERE guild_id = ? AND id = ?", (guild_id, warn_id))
        self.conn.commit()
        return cur.rowcount > 0

    def clear_warnings(self, guild_id: int, user_id: int) -> int:
        cur = self.conn.execute("DELETE FROM warnings WHERE guild_id = ? AND user_id = ?", (guild_id, user_id))
        self.conn.commit()
        return cur.rowcount
