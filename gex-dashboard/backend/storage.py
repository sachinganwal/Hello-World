"""Append-only SQLite log of GEX snapshots, for durability/audit across
restarts. The live dashboard is served from the in-memory state in
poller.py; this is just a history log, not a read path for the API."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager

from . import config
from .gex_engine import FlowSignal, Snapshot

_SCHEMA = """
CREATE TABLE IF NOT EXISTS gex_snapshots (
    ts REAL NOT NULL,
    expiry TEXT NOT NULL,
    spot REAL NOT NULL,
    net_gex REAL NOT NULL,
    gamma_flip REAL,
    signal_label TEXT,
    signal_bias TEXT
);
CREATE INDEX IF NOT EXISTS idx_gex_snapshots_ts ON gex_snapshots (ts);
"""


@contextmanager
def _conn():
    conn = sqlite3.connect(config.DB_PATH)
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    with _conn() as conn:
        conn.executescript(_SCHEMA)
        conn.commit()


def log_snapshot(snap: Snapshot, signal: FlowSignal) -> None:
    with _conn() as conn:
        conn.execute(
            "INSERT INTO gex_snapshots (ts, expiry, spot, net_gex, gamma_flip, signal_label, signal_bias) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (snap.ts, snap.expiry, snap.spot, snap.net_gex, snap.gamma_flip, signal.label, signal.bias),
        )
        conn.commit()
