"""Export incidents in formats that security operations tools already ingest: OCSF, CEF and syslog.

Every format is built from the same annotated incident that `GET /v1/incidents` returns (kind, triage state,
delivery lag). The contract is unchanged; nothing here adds fields to events.

OCSF (Open Cybersecurity Schema Framework), schema 1.10.0
    Release tag 1.10 (2026-11-20): https://github.com/ocsf/ocsf-schema/releases/tag/1.10
    Class: https://schema.ocsf.io/1.10.0/classes/detection_finding (Detection Finding, class_uid 2004,
    category Findings, category_uid 2). Raw definitions: events/findings/detection_finding.json,
    events/findings/finding.json, events/base_event.json, objects/{finding_info,metadata,product,device,
    observable}.json at https://raw.githubusercontent.com/ocsf/ocsf-schema/1.10/
    - Required attributes of the class: activity_id, category_uid, class_uid, finding_info, metadata,
      severity_id, time, type_uid. finding_info requires uid; metadata requires product and version; product
      needs at least one of name, uid; device requires type_id (and one of ip, mac, uid, name, hostname, ...);
      observable requires type_id.
    - type_uid = class_uid * 100 + activity_id (dictionary.json). We emit activity_id 1 (Create): 200401.
    - time is timestamp_t, milliseconds since the epoch.
    - severity_id: 0 Unknown, 1 Informational, 2 Low, 3 Medium, 4 High, 5 Critical, 6 Fatal, 99 Other.
    - status_id (finding): 1 New, 2 In Progress, 3 Suppressed, 4 Resolved.
    - device.type_id 12 is Router; observable.type_id 3 is MAC Address, 47 is Device Object: uid.
    - metadata.received_time: "when the event was first received in the event pipeline" (here: by the Fleet
      service); metadata.original_time keeps the gateway's timestamp string.
    - `unmapped` is the container for source-specific attributes: the TwinSpotter event goes there, under
      `unmapped.twinspotter`.

CEF (ArcSight Common Event Format), "Implementing ArcSight Common Event Format (CEF) - Version 27", July 2024
    https://www.microfocus.com/documentation/arcsight/arcsight-smartconnectors-25.1/pdfdoc/cef-implementation-standard/cef-implementation-standard.pdf
    - Header: CEF:Version|Device Vendor|Device Product|Device Version|Device Event Class ID|Name|Severity|Extension
    - Header fields escape `|` as `\\|` and `\\` as `\\\\`. Extension values escape `=` as `\\=` and `\\` as
      `\\\\`; newlines are written `\\n` (or `\\r`) and only in extension values. Pairs are space separated.
    - Severity 0-10 (0 Unknown, 1-3 Low, 4-6 Medium, 7-8 High, 9-10 Very-High).
    - rt, start: milliseconds since the epoch; smac: colon-separated MAC; cs1-cs6 with cs1Label..., cn1-cn3
      with cn1Label...; deviceExternalId (255), externalId (40), cat, msg (1023).

Syslog, RFC 5424 https://www.rfc-editor.org/rfc/rfc5424 (section 6), optional framing from RFC 6587
https://www.rfc-editor.org/rfc/rfc6587 (section 3.4.1 octet counting, 3.4.2 LF-terminated)
    - <PRI>1 TIMESTAMP HOSTNAME APP-NAME PROCID MSGID STRUCTURED-DATA [SP MSG]; PRI = facility * 8 + severity.
    - Facility 10 is security/authorization. Severity 2 Critical, 4 Warning, 5 Notice, 6 Informational.
    - NILVALUE is "-"; HOSTNAME at most 255, APP-NAME 48, PROCID 128, MSGID 32 printable US-ASCII.
    - A UTF-8 MSG starts with the BOM (EF BB BF).
"""

from __future__ import annotations

import json
from typing import Any, Iterable, Iterator, Literal

from . import __version__
from .contract import parse_utc
from .explain import explain_event

Format = Literal["ocsf", "cef", "syslog", "jsonl"]
FORMATS: tuple[str, ...] = ("ocsf", "cef", "syslog", "jsonl")

OCSF_VERSION = "1.10.0"
OCSF_CLASS_UID = 2004
OCSF_CATEGORY_UID = 2
OCSF_ACTIVITY_CREATE = 1
PRODUCT = {"name": "TwinSpotter Fleet", "vendor_name": "TwinSpotter", "version": __version__}

# Minimal required attributes of Detection Finding in OCSF 1.10.0 (see the module docstring), checked by
# `ocsf_missing` and by the tests.
OCSF_REQUIRED = ("activity_id", "category_uid", "class_uid", "finding_info", "metadata", "severity_id", "time", "type_uid")
OCSF_REQUIRED_OBJECTS = {
    "finding_info": ("uid",),
    "metadata": ("product", "version"),
    "device": ("type_id",),
}
OCSF_DEVICE_ONE_OF = ("ip", "mac", "uid", "name", "hostname", "instance_uid", "interface_uid", "interface_name")
OCSF_PRODUCT_ONE_OF = ("name", "uid")

# How each incident kind maps onto the three formats. A notice is a question (a same-name network to confirm),
# not a detection of an attack, so it is Low in OCSF and CEF and Notice in syslog.
OCSF_SEVERITY = {"alarm": (5, "Critical"), "warning": (3, "Medium"), "notice": (2, "Low"), "info": (1, "Informational")}
OCSF_STATUS = {
    "open": (1, "New"),
    "acknowledged": (2, "In Progress"),
    "known_neighbour": (3, "Suppressed"),
    "resolved": (4, "Resolved"),
}
CEF_SEVERITY = {"alarm": 10, "warning": 6, "notice": 3, "info": 1}
SYSLOG_FACILITY = 10  # security/authorization messages
SYSLOG_SEVERITY = {"alarm": 2, "warning": 4, "notice": 5, "info": 6}
SYSLOG_APP = "twinspotter"
BOM = "\ufeff"


def _ms(ts: str | None) -> int | None:
    return int(round(parse_utc(ts).timestamp() * 1000)) if ts else None


def title(inc: dict[str, Any]) -> str:
    """Plain title of an incident. Notices say so: they are not detections."""
    kind = inc.get("kind", "alarm")
    ssid = inc.get("ssid") or "?"
    if kind == "notice":
        return f"Notice (not an attack): same-name network to confirm on {ssid}"
    what = "Evil twin" if inc.get("type") == "twin_detected" else "Security downgrade"
    label = {"alarm": "alarm", "warning": "warning", "info": "info"}.get(kind, kind)
    return f"{what} {label} on {ssid}"


def description(inc: dict[str, Any]) -> str:
    e = explain_event(inc, "en")
    return f"{e['what_happened']} {e['what_it_means']}".strip()


def _twinspotter(inc: dict[str, Any]) -> dict[str, Any]:
    """The TwinSpotter incident as exported: the contract event plus the fleet's reading of it."""
    keep = {k: v for k, v in inc.items() if k != "triage"}
    keep["triage"] = inc.get("triage")
    return keep


# ---- OCSF -----------------------------------------------------------------------------------------------


def ocsf_finding(inc: dict[str, Any]) -> dict[str, Any]:
    """One OCSF 1.10.0 Detection Finding (class 2004, activity Create) for an annotated incident."""
    kind = inc.get("kind", "alarm")
    sev_id, sev = OCSF_SEVERITY[kind]
    st_id, st = OCSF_STATUS.get(inc.get("state", "open"), (99, "Other"))
    ts_ms = _ms(inc["ts"])
    metadata: dict[str, Any] = {
        "version": OCSF_VERSION,
        "product": dict(PRODUCT),
        "original_time": inc["ts"],
        "original_event_uid": inc["event_id"],
        "log_name": "twinspotter.incidents",
    }
    if inc.get("received_at"):
        metadata["received_time"] = _ms(inc["received_at"])
    out: dict[str, Any] = {
        "activity_id": OCSF_ACTIVITY_CREATE,
        "activity_name": "Create",
        "category_uid": OCSF_CATEGORY_UID,
        "category_name": "Findings",
        "class_uid": OCSF_CLASS_UID,
        "class_name": "Detection Finding",
        "type_uid": OCSF_CLASS_UID * 100 + OCSF_ACTIVITY_CREATE,
        "type_name": "Detection Finding: Create",
        "time": ts_ms,
        "timezone_offset": 0,
        "severity_id": sev_id,
        "severity": sev,
        "status_id": st_id,
        "status": st,
        "is_alert": kind in ("alarm", "warning"),
        "message": title(inc),
        "finding_info": {
            "uid": inc["event_id"],
            "title": title(inc),
            "desc": description(inc),
            "types": [inc["type"], kind],
            "created_time": ts_ms,
        },
        "metadata": metadata,
        "device": {
            "type_id": 12,
            "type": "Router",
            "uid": inc["home_id"],
            "name": inc["home_id"],
        },
        "observables": [
            {"name": "device.uid", "type_id": 47, "type": "Device Object: uid", "value": inc["home_id"]},
        ],
        "unmapped": {"twinspotter": _twinspotter(inc)},
    }
    if isinstance(inc.get("score"), (int, float)):
        out["confidence_score"] = int(round(inc["score"] * 100))
    if inc.get("subject_bssid"):
        out["observables"].insert(0, {
            "name": "unmapped.twinspotter.subject_bssid",
            "type_id": 3,
            "type": "MAC Address",
            "value": inc["subject_bssid"].lower(),
        })
    return out


def ocsf_missing(obj: dict[str, Any]) -> list[str]:
    """Required OCSF 1.10.0 Detection Finding attributes that `obj` lacks or gets wrong (empty: none)."""
    missing = [a for a in OCSF_REQUIRED if obj.get(a) in (None, "", {}, [])]
    for name, attrs in OCSF_REQUIRED_OBJECTS.items():
        sub = obj.get(name)
        if sub is None:
            continue
        missing += [f"{name}.{a}" for a in attrs if sub.get(a) in (None, "", {})]
    product = (obj.get("metadata") or {}).get("product") or {}
    if not any(product.get(a) for a in OCSF_PRODUCT_ONE_OF):
        missing.append("metadata.product.(name|uid)")
    if obj.get("device") is not None and not any(obj["device"].get(a) for a in OCSF_DEVICE_ONE_OF):
        missing.append("device.(ip|mac|uid|name|hostname|...)")
    for i, o in enumerate(obj.get("observables") or []):
        if o.get("type_id") is None:
            missing.append(f"observables[{i}].type_id")
    if obj.get("class_uid") != OCSF_CLASS_UID or obj.get("category_uid") != OCSF_CATEGORY_UID:
        missing.append("class_uid/category_uid")
    if obj.get("type_uid") != (obj.get("class_uid") or 0) * 100 + (obj.get("activity_id") or 0):
        missing.append("type_uid != class_uid * 100 + activity_id")
    if obj.get("severity_id") not in (0, 1, 2, 3, 4, 5, 6, 99):
        missing.append("severity_id")
    return missing


# ---- CEF ------------------------------------------------------------------------------------------------


def cef_header_escape(value: Any) -> str:
    """Header field: backslash and pipe escaped; header fields cannot hold line breaks (replaced by spaces)."""
    s = str(value).replace("\\", "\\\\").replace("|", "\\|")
    return s.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def cef_ext_escape(value: Any) -> str:
    """Extension value: backslash and equals sign escaped, line breaks written as \\n and \\r. Trailing spaces
    are dropped because the standard does not preserve them in the last value."""
    s = str(value).replace("\\", "\\\\").replace("=", "\\=")
    return s.replace("\r\n", "\\n").replace("\n", "\\n").replace("\r", "\\r").rstrip(" ")


def cef_line(inc: dict[str, Any]) -> str:
    """One CEF:0 line for an annotated incident."""
    kind = inc.get("kind", "alarm")
    header = [
        "CEF:0",
        cef_header_escape("TwinSpotter"),
        cef_header_escape("Fleet"),
        cef_header_escape(__version__),
        cef_header_escape(f"{inc['type']}:{kind}"),
        cef_header_escape(title(inc)[:512]),
        str(CEF_SEVERITY[kind]),
    ]
    ext: list[tuple[str, Any]] = [
        ("rt", _ms(inc.get("received_at")) or _ms(inc["ts"])),
        ("start", _ms(inc["ts"])),
        ("externalId", inc["event_id"]),
        ("deviceExternalId", inc["home_id"]),
        ("cat", inc["type"]),
        ("smac", (inc.get("subject_bssid") or "").lower() or None),
        ("msg", description(inc)[:1023]),
        ("cs1Label", "SSID"), ("cs1", inc.get("ssid")),
        ("cs2Label", "AttackerFingerprint"), ("cs2", inc.get("attacker_fp")),
        ("cs3Label", "Building"), ("cs3", inc.get("building_id")),
        ("cs4Label", "Kind"), ("cs4", kind),
        ("cs5Label", "TriageState"), ("cs5", inc.get("state", "open")),
        ("cs6Label", "AdvertisedSecurity"), ("cs6", inc.get("advertised_security")),
        ("cn1Label", "ScorePercent"), ("cn1", int(round(inc["score"] * 100)) if isinstance(inc.get("score"), (int, float)) else None),
        ("cn2Label", "DeliveryLagSeconds"), ("cn2", inc.get("delivery_lag_s")),
        ("cn3Label", "TimeToDetectMs"), ("cn3", inc.get("time_to_detect_ms")),
    ]
    pairs = []
    for i, (key, value) in enumerate(ext):
        if value is None or value == "":
            continue
        # a label without its value is noise
        if key.endswith("Label") and (i + 1 >= len(ext) or ext[i + 1][1] in (None, "")):
            continue
        pairs.append(f"{key}={cef_ext_escape(value)}")
    return "|".join(header) + "|" + " ".join(pairs)


# ---- syslog (RFC 5424) ----------------------------------------------------------------------------------


def _printusascii(value: str, max_len: int) -> str:
    s = "".join(ch for ch in value if 33 <= ord(ch) <= 126)[:max_len]
    return s or "-"


def syslog_message(inc: dict[str, Any], hostname: str = "twinspotter-fleet") -> str:
    """The incident's CEF line wrapped in an RFC 5424 message (no trailing newline, no framing)."""
    kind = inc.get("kind", "alarm")
    pri = SYSLOG_FACILITY * 8 + SYSLOG_SEVERITY[kind]
    ts = parse_utc(inc["ts"]).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    return (
        f"<{pri}>1 {ts} {_printusascii(hostname, 255)} {SYSLOG_APP} - {_printusascii(kind, 32)} - "
        f"{BOM}{cef_line(inc)}"
    )


def syslog_frame(message: str, framing: Literal["lf", "octet"] = "lf") -> str:
    """RFC 6587 framing: `octet` is MSG-LEN SP SYSLOG-MSG (length in octets), `lf` ends the message with LF."""
    if framing == "octet":
        return f"{len(message.encode('utf-8'))} {message}"
    return message + "\n"


# ---- streaming ------------------------------------------------------------------------------------------

MEDIA_TYPES = {
    "ocsf": "application/x-ndjson",
    "jsonl": "application/x-ndjson",
    "cef": "text/plain; charset=utf-8",
    "syslog": "text/plain; charset=utf-8",
}
EXTENSIONS = {"ocsf": "ocsf.jsonl", "jsonl": "jsonl", "cef": "cef", "syslog": "syslog"}


def lines(
    incidents: Iterable[dict[str, Any]],
    fmt: str,
    *,
    hostname: str = "twinspotter-fleet",
    framing: Literal["lf", "octet"] = "lf",
) -> Iterator[str]:
    """Each incident in `fmt`, one record per chunk (newline-terminated except octet-counted syslog)."""
    for inc in incidents:
        if fmt == "ocsf":
            yield json.dumps(ocsf_finding(inc), ensure_ascii=False, separators=(",", ":")) + "\n"
        elif fmt == "jsonl":
            yield json.dumps(inc, ensure_ascii=False, separators=(",", ":")) + "\n"
        elif fmt == "cef":
            yield cef_line(inc) + "\n"
        elif fmt == "syslog":
            yield syslog_frame(syslog_message(inc, hostname), framing)
        else:
            raise ValueError(f"format must be one of {', '.join(FORMATS)}")
