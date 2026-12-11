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
