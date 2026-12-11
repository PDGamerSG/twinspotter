"""Keyed device pseudonyms (pseudonym.py): off by default, HMAC with a per-home key when configured."""
import hashlib
import json
import os
import stat

import pytest

from twinspotter_edge import events as E
from twinspotter_edge import pseudonym as PS
from twinspotter_edge.cli import main
from twinspotter_edge.readiness import DeviceRecord, ReadinessCollector

MAC = "aa:bb:cc:dd:ee:ff"
KEY_A = "11" * 32
KEY_B = "22" * 32


def home(**over):
    h = {"home_id": "home-0001", "building_id": None, "security_mode": "WPA2", "aps": []}
    h.update(over)
    return h


def test_without_a_key_the_pseudonym_is_unchanged():
    old = "dev-" + hashlib.sha256(f"home-0001|{MAC}".encode()).hexdigest()[:6]
    assert E.hashed_id("home-0001", MAC) == old
    assert PS.device_id(home(), MAC) == old
    assert PS.device_id(home(), MAC.upper()) == old


def test_with_a_key_the_pseudonym_changes_and_keeps_its_shape():
    a = PS.device_id(home(id_key=KEY_A), MAC)
    assert a != PS.device_id(home(), MAC)
    assert a == PS.device_id(home(id_key=KEY_A), MAC)  # stable across runs
    assert a != PS.device_id(home(id_key=KEY_B), MAC)  # another key, another pseudonym
    assert a.startswith("dev-") and len(a) == 10 and all(c in "0123456789abcdef" for c in a[4:])
    assert PS.device_id(home(id_key=KEY_A), MAC, prefix="cli-").startswith("cli-")


def test_short_or_malformed_keys_are_refused():
    with pytest.raises(ValueError):
        PS.key_for(home(id_key="abcd"))
    with pytest.raises(ValueError):
        PS.key_for(home(id_key="zz" * 32))


def test_readiness_report_uses_the_key_and_never_carries_it():
    rec = DeviceRecord(MAC, 1.0, 8, {k: False for k in E.CAP_KEYS}, 5, "unknown", "Wi-Fi 5 client")
    col = ReadinessCollector(home(id_key=KEY_A))
    col.devices[MAC] = rec
    rep = col.report()
    assert rep["devices"][0]["device_id"] == PS.device_id(home(id_key=KEY_A), MAC)
    assert KEY_A not in json.dumps(rep)


def test_key_file_rotation_and_lookup(tmp_path):
    path = tmp_path / "id_key.json"
    ring = PS.init_keyring(path)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    h = home(id_key_file=str(path))
    first = PS.device_id(h, MAC)
    assert first == E.hashed_id("home-0001", MAC, key=bytes.fromhex(ring["current"]["key"]))
    with pytest.raises(FileExistsError):
        PS.init_keyring(path)
    ring2 = PS.rotate_keyring(path, keep=1)
    assert ring2["current"]["kid"] != ring["current"]["kid"]
    assert [k["kid"] for k in ring2["previous"]] == [ring["current"]["kid"]]
    second = PS.device_id(h, MAC)
    assert second != first
    ids = PS.lookup(h, MAC)
    assert [i["device_id"] for i in ids] == [second, first]
    assert ids[0]["current"] is True and ids[1]["current"] is False
    PS.rotate_keyring(path, keep=1)
    assert len(PS.load_keyring(path)["previous"]) == 1  # the oldest key is dropped
    PS.rotate_keyring(path, keep=0)
    assert PS.load_keyring(path)["previous"] == []


def test_cli_init_rotate_lookup(tmp_path, capsys):
    key = tmp_path / "k.json"
    h = tmp_path / "home.json"
    h.write_text(json.dumps(home(id_key_file=str(key))))
    assert main(["id-key", "init", "--file", str(key)]) == 0
    out = capsys.readouterr().out
    assert "kid" in out and PS.load_keyring(key)["current"]["key"] not in out  # the key is never printed
    assert main(["id-key", "rotate", "--file", str(key)]) == 0
    capsys.readouterr()
    assert main(["id-key", "lookup", "--home", str(h), "--mac", MAC]) == 0
    got = json.loads(capsys.readouterr().out)
    assert got[0]["device_id"] == PS.device_id(json.loads(h.read_text()), MAC)
    assert len(got) == 2
