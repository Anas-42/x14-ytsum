"""SQLite cache (single file, zero setup). Same design maps 1:1 to Redis/Postgres in production.

Three levels:
  transcripts  key = video_id + pipeline version          (shared across output languages)
  results      key = video_id + target language + version (instant repeat requests)
               (+ "|src=<order>" when a source order is forced, so forced runs never mix with auto runs)
  errors       key = video_id (+ variant), with TTL        (negative cache for definitive failures)
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager

from .config import CACHE_PATH, NEGATIVE_CACHE_TTL_S, PIPELINE_VERSION, RESULT_REVISION

_SCHEMA = """
CREATE TABLE IF NOT EXISTS transcripts (key TEXT PRIMARY KEY, data TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS results     (key TEXT PRIMARY KEY, data TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS errors      (key TEXT PRIMARY KEY, data TEXT NOT NULL, expires_at REAL NOT NULL);
"""


@contextmanager
def _db(path: str | None = None):
    path = os.path.abspath(path or CACHE_PATH)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    try:
        conn.executescript(_SCHEMA)
        yield conn
        conn.commit()
    finally:
        conn.close()


def transcript_key(video_id: str, variant: str = "") -> str:
    """`variant` is set only when the user forces a source order (e.g. "src=audio_asr"),
    so a forced run never reads or overwrites the normal (auto-fallback) cache entry."""
    return f"{video_id}|v{PIPELINE_VERSION}" + (f"|{variant}" if variant else "")


def result_key(video_id: str, lang: str, variant: str = "") -> str:
    return f"{video_id}|{lang}|v{PIPELINE_VERSION}.{RESULT_REVISION}" + (f"|{variant}" if variant else "")


def error_key(video_id: str, variant: str = "") -> str:
    """Negative-cache key. Forced single-source runs get their own key: one broken method
    (e.g. a wrong language guess → false NO_SPEECH) must never block the normal auto chain."""
    return video_id + (f"|{variant}" if variant else "")


def get(table: str, key: str, path: str | None = None) -> dict | None:
    with _db(path) as c:
        row = c.execute(f"SELECT data FROM {table} WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def put(table: str, key: str, data: dict, path: str | None = None) -> None:
    with _db(path) as c:
        c.execute(f"INSERT OR REPLACE INTO {table} (key, data, created_at) VALUES (?, ?, ?)",
                  (key, json.dumps(data, ensure_ascii=False), time.time()))


def get_error(video_id: str, path: str | None = None) -> dict | None:
    with _db(path) as c:
        row = c.execute("SELECT data, expires_at FROM errors WHERE key = ?", (video_id,)).fetchone()
        if row and row[1] < time.time():
            c.execute("DELETE FROM errors WHERE key = ?", (video_id,))
            return None
    return json.loads(row[0]) if row else None


def put_error(video_id: str, error: dict, path: str | None = None) -> None:
    ttl = NEGATIVE_CACHE_TTL_S.get(error.get("code", ""))
    if not ttl:
        return  # transient failures (ALL_SOURCES_FAILED, SUMMARY_FAILED…) are never cached
    with _db(path) as c:
        c.execute("INSERT OR REPLACE INTO errors (key, data, expires_at) VALUES (?, ?, ?)",
                  (video_id, json.dumps(error, ensure_ascii=False), time.time() + ttl))


def clear(path: str | None = None) -> None:
    with _db(path) as c:
        c.executescript("DELETE FROM transcripts; DELETE FROM results; DELETE FROM errors;")
