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


def env_int(name: str, default: int, minimum: int = 0) -> int:
    """Integer setting from the environment; a missing or unparseable value gives the default."""
    try:
        return max(minimum, int(os.environ.get(name, "").strip()))
    except ValueError:
        return default


def anthropic_api_key() -> str | None:
    """Key for the operator assistant (env ANTHROPIC_API_KEY). Without it the assistant is off."""
    return os.environ.get("ANTHROPIC_API_KEY", "").strip() or None


def sarvam_api_key() -> str | None:
    """Key for machine translation of explanations (env SARVAM_API_KEY). Without it only en, hi, ta."""
    return os.environ.get("SARVAM_API_KEY", "").strip() or None
