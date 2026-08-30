"""Tiny helper for opening the DuckDB demo database (read-only)."""

from __future__ import annotations

import os

import duckdb

DEFAULT_DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)), "data", "narrate.duckdb"
)


def connect(db_path: str | None = None) -> duckdb.DuckDBPyConnection:
    path = db_path or DEFAULT_DB_PATH
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"Database not found at {path}. "
            "Run:  python data/generate_demo_data.py"
        )
    return duckdb.connect(path, read_only=True)
