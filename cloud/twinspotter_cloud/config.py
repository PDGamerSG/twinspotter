"""Runtime settings read from the environment."""

from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
CLOUD_DIR = PACKAGE_DIR.parent
DEFAULT_DB = CLOUD_DIR / "data" / "fleet.db"
DEFAULT_PORT = 8787


def db_path() -> Path:
    """SQLite file used by the API, the MCP server and the seed command (env TWINSPOTTER_DB)."""
    return Path(os.environ.get("TWINSPOTTER_DB", str(DEFAULT_DB)))


def read_only() -> bool:
    """True when event ingest over HTTP is switched off (env TWINSPOTTER_READ_ONLY), for a public demo."""
    return os.environ.get("TWINSPOTTER_READ_ONLY", "").strip().lower() in {"1", "true", "yes"}


def static_dir() -> Path | None:
    """Directory of the built dashboard to serve next to the API (env TWINSPOTTER_STATIC_DIR)."""
    value = os.environ.get("TWINSPOTTER_STATIC_DIR", "").strip()
    return Path(value) if value else None
