"""Lightweight SQLite cache for tracking payloads & OAuth tokens to conserve free API quotas."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


class TrackingCache:
    """Stores serialized carrier API payloads with configurable TTL."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tracking_cache (
                    cache_key TEXT PRIMARY KEY,
                    carrier TEXT NOT NULL,
                    source TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    fetched_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS token_cache (
                    provider TEXT PRIMARY KEY,
                    access_token TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                )
                """
            )

    def get_tracking(self, cache_key: str, ttl_hours: float) -> tuple[str, Any] | None:
        if ttl_hours <= 0:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT source, payload_json, fetched_at FROM tracking_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
        if not row:
            return None
        source, payload_json, fetched_at_str = row
        fetched_at = datetime.fromisoformat(fetched_at_str)
        if datetime.now(timezone.utc) - fetched_at > timedelta(hours=ttl_hours):
            return None
        return source, json.loads(payload_json)

    def set_tracking(self, cache_key: str, carrier: str, source: str, payload: Any) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tracking_cache (cache_key, carrier, source, payload_json, fetched_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    carrier = excluded.carrier,
                    source = excluded.source,
                    payload_json = excluded.payload_json,
                    fetched_at = excluded.fetched_at
                """,
                (cache_key, carrier, source, json.dumps(payload), now_iso),
            )

    def get_token(self, provider: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT access_token, expires_at FROM token_cache WHERE provider = ?",
                (provider,),
            ).fetchone()
        if not row:
            return None
        token, expires_at_str = row
        expires_at = datetime.fromisoformat(expires_at_str)
        # Refresh 60 seconds before expiry
        if datetime.now(timezone.utc) >= expires_at - timedelta(seconds=60):
            return None
        return token

    def set_token(self, provider: str, access_token: str, expires_in_seconds: int) -> None:
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=max(60, expires_in_seconds))
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO token_cache (provider, access_token, expires_at)
                VALUES (?, ?, ?)
                ON CONFLICT(provider) DO UPDATE SET
                    access_token = excluded.access_token,
                    expires_at = excluded.expires_at
                """,
                (provider, access_token, expires_at.isoformat()),
            )
