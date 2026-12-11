from __future__ import annotations

import json
import pathlib
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from twinspotter_cloud.api import create_app  # noqa: E402
from twinspotter_cloud.store import Store  # noqa: E402

TWINSPOTTER_ROOT = pathlib.Path(__file__).resolve().parents[2]
SAMPLE_FILE = TWINSPOTTER_ROOT / "contracts" / "sample_events.jsonl"


def load_sample() -> list[dict]:
    return [json.loads(line) for line in SAMPLE_FILE.read_text().splitlines() if line.strip()]


@pytest.fixture
def sample_events() -> list[dict]:
    return load_sample()


@pytest.fixture
def store():
    s = Store(":memory:")
    yield s
    s.close()


@pytest.fixture
def client(store) -> TestClient:
    return TestClient(create_app(store))


@pytest.fixture
def seeded(client, sample_events) -> TestClient:
    r = client.post("/v1/events", json=sample_events)
    assert r.status_code == 200, r.text
    return client


@pytest.fixture
def anyio_backend():
    return "asyncio"
