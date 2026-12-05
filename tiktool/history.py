"""Historique des analyses, stocké dans une base SQLite locale."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    video_input TEXT,
    profile_input TEXT,
    result_json TEXT NOT NULL
)
"""


class History:
    def __init__(self, db_path: Path, limit: int = 200):
        self.db_path = db_path
        self.limit = limit
        with closing(self._connect()) as conn, conn:
            conn.execute(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def add(self, result: dict) -> int:
        with closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "INSERT INTO analyses (created_at, video_input, profile_input, result_json) "
                "VALUES (?, ?, ?, ?)",
                (result["created_at"], result["inputs"].get("video"),
                 result["inputs"].get("profile"), json.dumps(result, ensure_ascii=False)))
            new_id = cur.lastrowid
            # On ne garde que les `limit` analyses les plus récentes.
            conn.execute("DELETE FROM analyses WHERE id NOT IN "
                         "(SELECT id FROM analyses ORDER BY id DESC LIMIT ?)", (self.limit,))
        return new_id

    def list(self, limit: int = 50, offset: int = 0) -> list[dict]:
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT id, result_json FROM analyses ORDER BY id DESC "
                                "LIMIT ? OFFSET ?", (limit, offset)).fetchall()
        return [self._row(r) for r in rows]

    def get(self, entry_id: int) -> dict | None:
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT id, result_json FROM analyses WHERE id = ?",
                               (entry_id,)).fetchone()
        return self._row(row) if row else None

    def count(self) -> int:
        with closing(self._connect()) as conn:
            return conn.execute("SELECT COUNT(*) FROM analyses").fetchone()[0]

    def delete(self, entry_id: int) -> bool:
        with closing(self._connect()) as conn, conn:
            return conn.execute("DELETE FROM analyses WHERE id = ?", (entry_id,)).rowcount > 0

    def clear(self) -> int:
        with closing(self._connect()) as conn, conn:
            return conn.execute("DELETE FROM analyses").rowcount

    @staticmethod
    def _row(row: sqlite3.Row) -> dict:
        data = json.loads(row["result_json"])
        data["id"] = row["id"]
        return data
