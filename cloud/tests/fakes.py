"""Fake model and translation clients. No test talks to a real API."""

from __future__ import annotations

import copy
from types import SimpleNamespace
from typing import Any, Callable


def text(t: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=t)


def tool_use(name: str, args: dict[str, Any] | None = None, id: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=id or f"toolu_{name}", name=name, input=args or {})


def response(*content: SimpleNamespace, stop_reason: str | None = None) -> SimpleNamespace:
    if stop_reason is None:
        stop_reason = "tool_use" if any(b.type == "tool_use" for b in content) else "end_turn"
    usage = SimpleNamespace(input_tokens=100, output_tokens=20, cache_read_input_tokens=80, cache_creation_input_tokens=0)
    return SimpleNamespace(content=list(content), stop_reason=stop_reason, usage=usage, stop_details=None)


class _Messages:
    def __init__(self, owner: "FakeClaude"):
        self.owner = owner

    async def create(self, **kwargs: Any) -> SimpleNamespace:
        self.owner.calls.append(copy.deepcopy(kwargs))
        if self.owner.raise_exc is not None:
            raise self.owner.raise_exc
        return self.owner.next_response(kwargs)


class FakeClaude:
    """Stands in for `anthropic.AsyncAnthropic`: `await client.beta.messages.create(**kwargs)`.

    `script` is a list of responses returned in order, or a callable(kwargs, turn) -> response.
    Every request is recorded in `calls` (deep-copied, so later mutation of the message list
    does not change what was sent).
    """

    def __init__(self, script: list[SimpleNamespace] | Callable[[dict, int], SimpleNamespace] | None = None):
        self.script = script if script is not None else [response(text("ok"))]
        self.calls: list[dict[str, Any]] = []
        self.raise_exc: Exception | None = None
        self.beta = SimpleNamespace(messages=_Messages(self))

    def next_response(self, kwargs: dict[str, Any]) -> SimpleNamespace:
        turn = len(self.calls) - 1
        if callable(self.script):
            return self.script(kwargs, turn)
        return self.script[min(turn, len(self.script) - 1)]


class FakeTranslator:
    """Stands in for the Sarvam client: `translate(text, target_code) -> str`."""

    def __init__(self, fn: Callable[[str, str], str] | None = None):
        self.fn = fn or (lambda t, target: f"[{target}] {t}")
        self.calls: list[tuple[str, str]] = []

    def translate(self, text: str, target_code: str) -> str:
        self.calls.append((text, target_code))
        return self.fn(text, target_code)


class Clock:
    """Controllable wall clock (epoch seconds) for rate-limit tests."""

    def __init__(self, t: float = 1_797_000_000.0):  # 2026-12-11
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds
