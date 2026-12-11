"""Command line: serve the API, seed the database, write a development seed, or run the MCP server."""

from __future__ import annotations

import argparse
import os
import sys

from .config import DEFAULT_PORT, db_path


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m twinspotter_cloud")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="run the HTTP API")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=DEFAULT_PORT)
    s.add_argument("--db", default=None, help="SQLite file (default: $TWINSPOTTER_DB or cloud/data/fleet.db)")

    sd = sub.add_parser("seed", help="load a contract events file (JSON Lines)")
    sd.add_argument("file")
    sd.add_argument("--db", default=None)
    sd.add_argument("--reset", action="store_true", help="delete all stored events first")

    dv = sub.add_parser("devseed", help="write the development seed events file")
    dv.add_argument("--out", required=True)
    dv.add_argument("--seed", type=int, default=42)

    m = sub.add_parser("mcp", help="run the MCP server on stdio")
    m.add_argument("--db", default=None)

    a = ap.parse_args(argv)
    if getattr(a, "db", None):
        os.environ["TWINSPOTTER_DB"] = a.db

    if a.cmd == "serve":
        import uvicorn

        from .api import create_app

        print(f"TwinSpotter Fleet API on http://{a.host}:{a.port}  (db: {db_path()})", file=sys.stderr)
        uvicorn.run(create_app(), host=a.host, port=a.port, log_level="info")
    elif a.cmd == "seed":
        from .seed import seed_file

        r = seed_file(a.file, db_path(), reset=a.reset)
        print(f"{a.file}: {r.summary()}  (db: {db_path()})")
        for rej in r.rejected[:20]:
            print(f"  line {rej['line']}: {'; '.join(rej['errors'])}")
        if len(r.rejected) > 20:
            print(f"  ... and {len(r.rejected) - 20} more rejected lines")
        if r.conflicts:
            print(f"  conflicting event_ids (kept first copy): {', '.join(r.conflicts[:10])}")
        sys.exit(1 if r.rejected and not r.accepted and not r.duplicates else 0)
    elif a.cmd == "devseed":
        from .devseed import write

        n = write(a.out, a.seed)
        print(f"wrote {n} events to {a.out}")
    elif a.cmd == "mcp":
        from .mcp_server import main as mcp_main

        mcp_main()


if __name__ == "__main__":
    main()
