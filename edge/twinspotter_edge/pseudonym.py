"""Keyed device pseudonyms.

Device and client addresses leave the home only as a 6-character pseudonym (`dev-xxxxxx`, `client_id`). Without
a key the pseudonym is `sha256(home_id|mac)[:6]`: anyone who holds an event and guesses an address can recompute
it. With a per-home secret key it is `HMAC-SHA256(key, home_id|mac)[:6]`, which nobody without the key can
recompute. Same length and alphabet either way, so the event contract does not change.

The key comes from the home configuration, and never leaves the gateway:
- `id_key_file`: path to a key file written by `python -m twinspotter_edge id-key init` (preferred), or
- `id_key`: the key itself as hex (at least 16 bytes), for tests and simple set-ups.
With neither, the unkeyed pseudonym is used, which keeps the simulator, the benchmark and existing data unchanged.

Key file (JSON, mode 0600): `{"current": {"kid", "key", "created"}, "previous": [{"kid", "key", "created",
"retired"}, ...]}`. `id-key rotate` makes a new current key and keeps the last `keep` previous keys, so the
gateway can still say which old pseudonym was which device (`id-key lookup`); with `keep 0` the old pseudonyms
cannot be linked to the new ones by anyone. After a rotation every device gets a new pseudonym in the cloud.
"""
from __future__ import annotations

import json
import os
import secrets
import time
from functools import lru_cache
from pathlib import Path
from typing import Optional

from . import events as E

KEY_BYTES = 32
MIN_KEY_BYTES = 16


def _parse_key(value: str) -> bytes:
    try:
        key = bytes.fromhex(value.strip())
    except ValueError:
        raise ValueError("pseudonym key must be hexadecimal") from None
    if len(key) < MIN_KEY_BYTES:
        raise ValueError(f"pseudonym key must be at least {MIN_KEY_BYTES} bytes ({2 * MIN_KEY_BYTES} hex digits)")
    return key


@lru_cache(maxsize=16)
def _read(path: str, mtime_ns: int, size: int) -> dict:
    with open(path, encoding="utf-8") as f:
        ring = json.load(f)
    if not isinstance(ring, dict) or not isinstance(ring.get("current"), dict):
        raise ValueError(f"{path}: not a pseudonym key file")
    _parse_key(ring["current"]["key"])
    return ring


def load_keyring(path: str | os.PathLike) -> dict:
    st = os.stat(path)
    return json.loads(json.dumps(_read(str(path), st.st_mtime_ns, st.st_size)))


def _write(path: Path, ring: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(ring, f, indent=2)
        f.write("\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _new_key() -> dict:
    return {"kid": secrets.token_hex(4), "key": secrets.token_hex(KEY_BYTES), "created": E.iso_ts(time.time())}


def init_keyring(path: str | os.PathLike) -> dict:
    """Write a new key file. Refuses to overwrite one (rotate it instead)."""
    p = Path(path)
    if p.exists():
        raise FileExistsError(f"{p} exists; use rotate")
    ring = {"current": _new_key(), "previous": []}
    _write(p, ring)
    return ring


def rotate_keyring(path: str | os.PathLike, keep: int = 1) -> dict:
    """Make a new current key; keep the last `keep` previous keys (0 drops them all)."""
    p = Path(path)
    ring = load_keyring(p)
    old = dict(ring["current"], retired=E.iso_ts(time.time()))
    previous = [old, *ring.get("previous", [])][: max(0, keep)]
    ring = {"current": _new_key(), "previous": previous}
    _write(p, ring)
    return ring


def key_for(home: dict) -> Optional[bytes]:
    """The home's pseudonym key, or None when none is configured."""
    if home.get("id_key_file"):
        return _parse_key(load_keyring(home["id_key_file"])["current"]["key"])
    if home.get("id_key"):
        return _parse_key(str(home["id_key"]))
    return None


def device_id(home: dict, mac: str, prefix: str = "dev-") -> str:
    """Pseudonym of a device or client address in this home: keyed when the home has a key."""
    return E.hashed_id(home["home_id"], mac, prefix, key=key_for(home))


def lookup(home: dict, mac: str, prefix: str = "dev-") -> list[dict]:
    """The address's pseudonym under the current key and every kept previous key, newest first (local support
    tool: which pseudonym in the cloud is this device)."""
    if not home.get("id_key_file"):
        key = key_for(home)
        return [{"kid": None, "current": True, "device_id": E.hashed_id(home["home_id"], mac, prefix, key=key)}]
    ring = load_keyring(home["id_key_file"])
    out = []
    for i, k in enumerate([ring["current"], *ring.get("previous", [])]):
        out.append({"kid": k["kid"], "current": i == 0,
                    "device_id": E.hashed_id(home["home_id"], mac, prefix, key=_parse_key(k["key"]))})
    return out
