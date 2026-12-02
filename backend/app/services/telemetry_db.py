"""
telemetry_db.py
---------------
Thread-safe SQLite storage layer for live telemetry (separate from TinyDB).

Features:
- Default database path: backend/app/telemetry.db (overridable via NEUROTWIN_TELEMETRY_DB for tests).
- SQLite WAL mode enabled on initialization.
- Protected by one process-wide reentrant lock (telemetry_lock).
- Strictly parameterized SQL queries throughout.
- 14-day retention pruning executed on startup.
- Synchronous functions meant to be invoked via asyncio.to_thread(...) from async routes.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

_APP_DIR = Path(__file__).resolve().parent.parent  # backend/app
DEFAULT_TELEMETRY_DB_PATH = str(_APP_DIR / "telemetry.db")
RETENTION_DAYS_DEFAULT = 14

# Process-wide lock protecting SQLite operations
telemetry_lock = threading.RLock()
_initialized_paths: set[str] = set()


def get_telemetry_db_path(db_path: Optional[str] = None) -> str:
    if db_path:
        return os.path.abspath(db_path)
    env_override = os.environ.get("NEUROTWIN_TELEMETRY_DB", "").strip()
    if env_override:
        return os.path.abspath(env_override)
    return os.path.abspath(DEFAULT_TELEMETRY_DB_PATH)


def _connect(resolved_path: str) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(resolved_path), exist_ok=True)
    conn = sqlite3.connect(resolved_path, timeout=10.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def init_telemetry_db(
    db_path: Optional[str] = None,
    retention_days: int = RETENTION_DAYS_DEFAULT,
    now_ts: Optional[float] = None,
) -> dict:
    """
    Create telemetry tables/indexes in WAL mode and delete rows older than `retention_days`.
    """
    resolved = get_telemetry_db_path(db_path)
    cutoff = (now_ts if now_ts is not None else time.time()) - float(retention_days) * 86400.0

    with telemetry_lock:
        conn = _connect(resolved)
        try:
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS vitals (
                        ts REAL NOT NULL,
                        patient_id TEXT NOT NULL,
                        hr REAL NOT NULL,
                        temp REAL,
                        off1 INTEGER NOT NULL,
                        off2 INTEGER NOT NULL,
                        source TEXT NOT NULL,
                        mode TEXT NOT NULL
                    );
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_vitals_patient_ts ON vitals(patient_id, ts);"
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS eeg_bands (
                        ts REAL NOT NULL,
                        patient_id TEXT NOT NULL,
                        window_s REAL NOT NULL,
                        ch TEXT NOT NULL,
                        delta REAL NOT NULL,
                        theta REAL NOT NULL,
                        alpha REAL NOT NULL,
                        beta REAL NOT NULL,
                        quality REAL NOT NULL,
                        source TEXT NOT NULL,
                        mode TEXT NOT NULL
                    );
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_eeg_bands_patient_ts ON eeg_bands(patient_id, ts);"
                )

                cur_v = conn.execute("DELETE FROM vitals WHERE ts < ?;", (cutoff,))
                cur_b = conn.execute("DELETE FROM eeg_bands WHERE ts < ?;", (cutoff,))
                pruned_vitals = cur_v.rowcount
                pruned_bands = cur_b.rowcount

            _initialized_paths.add(resolved)
            logger.info(
                "Telemetry SQLite initialized at %s (WAL) — pruned %d vitals, %d eeg_bands older than %d days",
                resolved,
                pruned_vitals,
                pruned_bands,
                retention_days,
            )
            return {
                "db_path": resolved,
                "pruned_vitals": pruned_vitals,
                "pruned_eeg_bands": pruned_bands,
            }
        finally:
            conn.close()


def _ensure_initialized(resolved_path: str) -> None:
    if resolved_path not in _initialized_paths or not os.path.exists(resolved_path):
        init_telemetry_db(db_path=resolved_path)


def insert_vital_row(
    ts: float,
    patient_id: str,
    hr: float,
    temp: Optional[float],
    off1: int,
    off2: int,
    source: str,
    mode: str,
    db_path: Optional[str] = None,
) -> None:
    resolved = get_telemetry_db_path(db_path)
    with telemetry_lock:
        _ensure_initialized(resolved)
        conn = _connect(resolved)
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO vitals (ts, patient_id, hr, temp, off1, off2, source, mode)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        float(ts),
                        str(patient_id),
                        float(hr),
                        float(temp) if temp is not None else None,
                        int(off1),
                        int(off2),
                        str(source),
                        str(mode),
                    ),
                )
        finally:
            conn.close()


def insert_eeg_band_rows(rows: Sequence[dict], db_path: Optional[str] = None) -> None:
    if not rows:
        return
    resolved = get_telemetry_db_path(db_path)
    params = [
        (
            float(r["ts"]),
            str(r["patient_id"]),
            float(r["window_s"]),
            str(r["ch"]),
            float(r["delta"]),
            float(r["theta"]),
            float(r["alpha"]),
            float(r["beta"]),
            float(r["quality"]),
            str(r["source"]),
            str(r["mode"]),
        )
        for r in rows
    ]
    with telemetry_lock:
        _ensure_initialized(resolved)
        conn = _connect(resolved)
        try:
            with conn:
                conn.executemany(
                    """
                    INSERT INTO eeg_bands (
                        ts, patient_id, window_s, ch,
                        delta, theta, alpha, beta,
                        quality, source, mode
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    params,
                )
        finally:
            conn.close()


def query_history(
    patient_id: str,
    minutes: int = 30,
    now_ts: Optional[float] = None,
    db_path: Optional[str] = None,
    max_rows: int = 20000,
) -> Dict[str, List[dict]]:
    resolved = get_telemetry_db_path(db_path)
    cutoff = (now_ts if now_ts is not None else time.time()) - float(minutes) * 60.0

    with telemetry_lock:
        _ensure_initialized(resolved)
        conn = _connect(resolved)
        try:
            v_cur = conn.execute(
                """
                SELECT ts, patient_id, hr, temp, off1, off2, source, mode
                FROM vitals
                WHERE patient_id = ? AND ts >= ?
                ORDER BY ts ASC
                LIMIT ?;
                """,
                (str(patient_id), float(cutoff), int(max_rows)),
            )
            vitals = [dict(row) for row in v_cur.fetchall()]

            b_cur = conn.execute(
                """
                SELECT ts, patient_id, window_s, ch, delta, theta, alpha, beta, quality, source, mode
                FROM eeg_bands
                WHERE patient_id = ? AND ts >= ?
                ORDER BY ts ASC
                LIMIT ?;
                """,
                (str(patient_id), float(cutoff), int(max_rows)),
            )
            bands = [dict(row) for row in b_cur.fetchall()]
            return {"vitals": vitals, "eeg_bands": bands}
        finally:
            conn.close()


def query_latest_telemetry(
    patient_id: str,
    db_path: Optional[str] = None,
) -> dict:
    resolved = get_telemetry_db_path(db_path)
    with telemetry_lock:
        _ensure_initialized(resolved)
        conn = _connect(resolved)
        try:
            v_row = conn.execute(
                """
                SELECT ts, patient_id, hr, temp, off1, off2, source, mode
                FROM vitals
                WHERE patient_id = ?
                ORDER BY ts DESC
                LIMIT 1;
                """,
                (str(patient_id),),
            ).fetchone()

            temp_row = conn.execute(
                """
                SELECT ts, temp
                FROM vitals
                WHERE patient_id = ? AND temp IS NOT NULL
                ORDER BY ts DESC
                LIMIT 1;
                """,
                (str(patient_id),),
            ).fetchone()

            ch1_row = conn.execute(
                """
                SELECT ts, window_s, ch, delta, theta, alpha, beta, quality, source, mode
                FROM eeg_bands
                WHERE patient_id = ? AND ch = 'ch1'
                ORDER BY ts DESC
                LIMIT 1;
                """,
                (str(patient_id),),
            ).fetchone()

            ch2_row = conn.execute(
                """
                SELECT ts, window_s, ch, delta, theta, alpha, beta, quality, source, mode
                FROM eeg_bands
                WHERE patient_id = ? AND ch = 'ch2'
                ORDER BY ts DESC
                LIMIT 1;
                """,
                (str(patient_id),),
            ).fetchone()

            return {
                "vital": dict(v_row) if v_row else None,
                "latest_temp": dict(temp_row) if temp_row else None,
                "ch1": dict(ch1_row) if ch1_row else None,
                "ch2": dict(ch2_row) if ch2_row else None,
            }
        finally:
            conn.close()

