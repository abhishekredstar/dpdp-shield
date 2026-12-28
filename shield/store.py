"""Consent log and erasure.

Uses a local SQLite file by default. If TURSO_DATABASE_URL is set, the same SQL
goes to Turso (hosted SQLite) over HTTP, because Vercel's own disk is temporary.
"""
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from typing import Dict

import httpx

SCHEMA = """CREATE TABLE IF NOT EXISTS consent_log (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    user_id TEXT NOT NULL,
    purpose TEXT NOT NULL,
    counts TEXT NOT NULL,
    masked_sha256 TEXT NOT NULL
)"""


class SQLite:
    name = "sqlite"

    def __init__(self, path: str):
        self.path = path

    def run(self, sql, args=()):
        """Return (rows, number of rows changed)."""
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("PRAGMA secure_delete = ON")  # overwrite erased rows on disk
            cur = db.execute(sql, args)
            return cur.fetchall(), max(cur.rowcount, 0)


class Turso:
    name = "turso"

    def __init__(self, url: str, token: str):
        self.http = httpx.Client(
            base_url=url.replace("libsql://", "https://"),
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
        )

    def run(self, sql, args=()):
        typed = [
            {"type": "integer", "value": str(a)} if isinstance(a, int) else {"type": "text", "value": a}
            for a in args
        ]
        response = self.http.post("/v2/pipeline", json={"requests": [
            {"type": "execute", "stmt": {"sql": sql, "args": typed}}, {"type": "close"},
        ]})
        response.raise_for_status()
        first = response.json()["results"][0]
        if first["type"] != "ok":
            raise RuntimeError("Turso rejected the query")
        result = first["response"]["result"]
        rows = [
            tuple(int(c["value"]) if c["type"] == "integer" else c.get("value") for c in row)
            for row in result["rows"]
        ]
        return rows, result["affected_row_count"]


class ConsentLog:
    def __init__(self, db):
        self.db = db
        db.run(SCHEMA)

    def record(self, user_id: str, purpose: str, counts: Dict[str, int], masked_sha256: str) -> None:
        self.db.run(
            "INSERT INTO consent_log (ts, user_id, purpose, counts, masked_sha256) VALUES (?, ?, ?, ?, ?)",
            (datetime.now(timezone.utc).isoformat(timespec="seconds"), user_id, purpose,
             json.dumps(counts), masked_sha256),
        )

    def erase(self, user_id: str) -> Dict[str, int]:
        _, deleted = self.db.run("DELETE FROM consent_log WHERE user_id = ?", (user_id,))
        rows, _ = self.db.run("SELECT COUNT(*) FROM consent_log WHERE user_id = ?", (user_id,))
        return {"rows_deleted": deleted, "rows_remaining": rows[0][0]}

    def summary(self, limit: int = 50) -> dict:
        rows, _ = self.db.run(
            "SELECT ts, user_id, purpose, counts, masked_sha256 FROM consent_log ORDER BY id DESC LIMIT ?",
            (limit,))
        by_type, _ = self.db.run(
            "SELECT j.key, SUM(j.value) FROM consent_log, json_each(consent_log.counts) AS j GROUP BY j.key")
        calls, _ = self.db.run("SELECT COUNT(*), COUNT(DISTINCT user_id) FROM consent_log")
        return {
            "calls": calls[0][0],
            "users": calls[0][1],
            "by_type": dict(by_type),
            # The page is public, so user IDs and hashes are shortened.
            "rows": [
                {"ts": ts, "user": user[:6] + "…", "purpose": purpose,
                 "counts": json.loads(counts), "hash": digest[:10]}
                for ts, user, purpose, counts, digest in rows
            ],
        }


def open_log() -> ConsentLog:
    url = os.getenv("TURSO_DATABASE_URL")
    if url:
        return ConsentLog(Turso(url, os.getenv("TURSO_AUTH_TOKEN", "")))
    default = "/tmp/dpdp_shield.db" if os.getenv("VERCEL") else "dpdp_shield.db"
    return ConsentLog(SQLite(os.getenv("DB_PATH") or default))
