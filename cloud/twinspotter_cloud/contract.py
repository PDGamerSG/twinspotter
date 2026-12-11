"""Event contract, schema version 1 (frozen).

The models mirror section 8 of the design. Validation is strict: no type
coercion ("2" is not an integer), no fields outside the contract, and
nullable fields must still be present.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Annotated, Any, Literal, Union

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

INCIDENT_TYPES = ("twin_detected", "downgrade_attempt")
EVENT_TYPES = ("twin_detected", "downgrade_attempt", "readiness_report", "heartbeat")
SEVERITIES = ("info", "warning", "critical")
SEVERITY_RANK = {s: i for i, s in enumerate(SEVERITIES)}
VERDICTS = ("wpa3_ready", "needs_transition", "legacy")
SECURITY_MODES = ("WPA2", "WPA3-transition", "WPA3")


def _uuid(v: str) -> str:
    if not UUID_RE.match(v):
        raise ValueError("must be a UUID (8-4-4-4-12 hexadecimal)")
    return v


def parse_utc(v: str) -> datetime:
    """Parse an ISO 8601 timestamp that must carry a UTC offset."""
    try:
        dt = datetime.fromisoformat(v)
    except ValueError as exc:
        raise ValueError("must be an ISO 8601 timestamp") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("must include a UTC offset (Z)")
    if dt.utcoffset().total_seconds() != 0:
        raise ValueError("must be in UTC")
    return dt.astimezone(timezone.utc)


def format_utc(dt: datetime) -> str:
    dt = dt.astimezone(timezone.utc)
    if dt.microsecond:
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _utc(v: str) -> str:
    parse_utc(v)
    return v


NonEmpty = Annotated[str, Field(min_length=1)]
Uuid = Annotated[str, AfterValidator(_uuid)]
UtcTs = Annotated[str, AfterValidator(_utc)]
Unit = Annotated[float, Field(ge=0, le=1)]
NonNegInt = Annotated[int, Field(ge=0)]


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class _Common(_Strict):
    schema_: Literal[1] = Field(alias="schema")
    event_id: Uuid
    home_id: NonEmpty
    building_id: NonEmpty | None
    ts: UtcTs
    severity: Literal["info", "warning", "critical"]

    model_config = ConfigDict(strict=True, extra="forbid", populate_by_name=False)


class Evidence(_Strict):
    check: NonEmpty
    witness_id: NonEmpty
    observed: str
    expected: str
    weight: Unit


class _Incident(_Common):
    ssid: str
    subject_bssid: NonEmpty
    bssid_cloned: bool
    score: Unit
    witnesses_total: Annotated[int, Field(ge=1)]
    witnesses_heard: list[NonEmpty]
    evidence: list[Evidence]
    attacker_fp: NonEmpty
    time_to_detect_ms: NonNegInt
    advertised_security: NonEmpty
    client_id: NonEmpty | None

    @model_validator(mode="after")
    def _heard_within_total(self) -> "_Incident":
        if len(self.witnesses_heard) > self.witnesses_total:
            raise ValueError("witnesses_heard has more entries than witnesses_total")
        return self


class TwinDetected(_Incident):
    type: Literal["twin_detected"]


class DowngradeAttempt(_Incident):
    type: Literal["downgrade_attempt"]


class Caps(_Strict):
    pmf_capable: bool
    pmf_required: bool
    sae: bool
    sae_ext_key: bool
    h2e: bool
    gcmp256: bool
    beacon_protection: bool
    mlo: bool


class Device(_Strict):
    device_id: NonEmpty
    vendor: str
    model_hint: str
    wifi_gen: NonNegInt
    caps: Caps
    verdict: Literal["wpa3_ready", "needs_transition", "legacy"]


class PlanStep(_Strict):
    step: NonNegInt
    action: NonEmpty
    detail: str


class ReadinessReport(_Common):
    type: Literal["readiness_report"]
    home_score: Annotated[int, Field(ge=0, le=100)]
    security_mode: Literal["WPA2", "WPA3-transition", "WPA3"]
    devices: list[Device]
    plan: list[PlanStep]


class Heartbeat(_Common):
    type: Literal["heartbeat"]
    witnesses_online: NonNegInt
    frames_processed: NonNegInt
    cpu_pct: Annotated[float, Field(ge=0)]
    mem_mb: Annotated[float, Field(ge=0)]


Event = Annotated[
    Union[TwinDetected, DowngradeAttempt, ReadinessReport, Heartbeat],
    Field(discriminator="type"),
]
_ADAPTER: TypeAdapter[Any] = TypeAdapter(Event)


class ContractError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def _format(err: ValidationError) -> list[str]:
    out = []
    for e in err.errors(include_url=False):
        loc = ".".join(str(p) for p in e["loc"]) or "event"
        out.append(f"{loc}: {e['msg']}")
    return out


def validate_event(raw: Any) -> dict[str, Any]:
    """Validate one event against the contract. Returns the event unchanged, or raises ContractError."""
    if not isinstance(raw, dict):
        raise ContractError(["event: must be a JSON object"])
    t = raw.get("type")
    if t not in EVENT_TYPES:
        raise ContractError([f"type: must be one of {', '.join(EVENT_TYPES)}"])
    try:
        _ADAPTER.validate_python(raw)
    except ValidationError as exc:
        raise ContractError(_format(exc)) from None
    return raw
