"""Tiny, dependency-free loader for a local .env file.

Reads KEY=VALUE lines from a .env in the project root and puts them into
os.environ (without overwriting anything already set in the real environment).
This is only for local convenience - production should use real env vars.
"""

from __future__ import annotations

import os


def load_dotenv(path: str | None = None) -> None:
    if path is None:
        # project root = parent of the narrate/ package
        path = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")
    if not os.path.exists(path):
        return
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                # Real environment variables take precedence over the file.
                if key and key not in os.environ:
                    os.environ[key] = value
    except Exception:
        # A malformed .env should never crash the app.
        pass
