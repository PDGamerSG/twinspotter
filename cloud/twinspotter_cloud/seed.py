"""Load a contract events file (JSON Lines) into the Fleet database."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .store import Store


@dataclass
class SeedResult:
    accepted: int = 0
    duplicates: int = 0
    conflicts: list[str] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"accepted {self.accepted}, duplicates {self.duplicates}, "
            f"conflicts {len(self.conflicts)}, rejected {len(self.rejected)}"
        )


def seed_file(path: str | Path, db: str | Path, reset: bool = False) -> SeedResult:
    """Read one event per line. Blank lines are skipped; bad lines are reported with their line number."""
    result = SeedResult()
    events: list[Any] = []
    line_of: list[int] = []
    with open(path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, start=1):
            if not line.strip():
                continue
            try:
                events.append(json.loads(line))
                line_of.append(n)
            except json.JSONDecodeError as exc:
                result.rejected.append({"line": n, "event_id": None, "errors": [f"invalid JSON: {exc.msg}"]})
    store = Store(db)
    try:
        if reset:
            store.reset()
        # A file is a backfill: its delivery time is unknown, so each event counts as received at its own ts.
        r = store.ingest(events, received_at=lambda ev: ev["ts"])
    finally:
        store.close()
    result.accepted, result.duplicates, result.conflicts = r.accepted, r.duplicates, r.conflicts
    for rej in r.rejected:
        result.rejected.append({"line": line_of[rej["index"]], "event_id": rej["event_id"], "errors": rej["errors"]})
    result.rejected.sort(key=lambda x: x["line"])
    return result
