"""Machine translation of explanations into more Indian languages (Sarvam), with a safety check.

English, Hindi and Tamil come from fixed templates (`explain.py`). When SARVAM_API_KEY is set,
eight more languages are offered by translating the English template output with Sarvam's
`/translate` API. Every identifier and number in the English text must come through unchanged;
if any is missing or altered the English text is returned instead, flagged as withheld.
Results are cached in SQLite by event, language and template version.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol

import httpx2

from . import explain
from .store import Store

SARVAM_URL = "https://api.sarvam.ai/translate"
SARVAM_MODEL = "sarvam-translate:v1"
SARVAM_MAX_CHARS = 2000  # input limit of sarvam-translate:v1

# code, English name, native name, Sarvam language code (None = fixed template)
LANGUAGES: list[tuple[str, str, str, str | None]] = [
    ("en", "English", "English", None),
    ("hi", "Hindi", "हिन्दी", None),
    ("ta", "Tamil", "தமிழ்", None),
    ("bn", "Bengali", "বাংলা", "bn-IN"),
    ("te", "Telugu", "తెలుగు", "te-IN"),
    ("mr", "Marathi", "मराठी", "mr-IN"),
    ("kn", "Kannada", "ಕನ್ನಡ", "kn-IN"),
    ("ml", "Malayalam", "മലയാളം", "ml-IN"),
    ("gu", "Gujarati", "ગુજરાતી", "gu-IN"),
    ("pa", "Punjabi", "ਪੰਜਾਬੀ", "pa-IN"),
    ("or", "Odia", "ଓଡ଼ିଆ", "od-IN"),
]
TEMPLATE_LANGS = tuple(c for c, *_, target in LANGUAGES if target is None)
MT_TARGET = {c: target for c, *_, target in LANGUAGES if target is not None}
NAMES = {c: name for c, name, *_ in LANGUAGES}

TEXT_FIELDS = ("title", "what_happened", "what_it_means", "what_to_do", "urgency")
LIST_FIELDS = ("evidence", "steps")


class TranslationError(RuntimeError):
    """The translation service could not translate (network, quota, bad input)."""


class Translator(Protocol):
    def translate(self, text: str, target_code: str) -> str: ...


class SarvamTranslator:
    """Client for Sarvam's text translation endpoint (English to one Indian language)."""

    def __init__(self, api_key: str, http: httpx2.Client | None = None, timeout: float = 20.0):
        self.api_key = api_key
        self.http = http or httpx2.Client(timeout=timeout)

    def translate(self, text: str, target_code: str) -> str:
        if len(text) > SARVAM_MAX_CHARS:
            raise TranslationError(f"input longer than {SARVAM_MAX_CHARS} characters")
        try:
            r = self.http.post(
                SARVAM_URL,
                headers={"api-subscription-key": self.api_key},
                json={
                    "input": text,
                    "source_language_code": "en-IN",
                    "target_language_code": target_code,
                    "model": SARVAM_MODEL,
                    "mode": "formal",
                    # Western digits, so numbers can be compared with the English text.
                    "numerals_format": "international",
                },
            )
        except httpx2.HTTPError as exc:
            raise TranslationError(f"translation service unreachable ({type(exc).__name__})") from None
        if r.status_code != 200:
            raise TranslationError(f"translation service unavailable (HTTP {r.status_code})")
        try:
            out = r.json()["translated_text"]
        except (ValueError, KeyError, TypeError):
            raise TranslationError("translation service returned an unexpected response") from None
        if not isinstance(out, str):
            raise TranslationError("translation service returned an unexpected response")
        return out


# ---- identifier and number check --------------------------------------------------------

_TOKEN_PATTERNS = [
    re.compile(r'"([^"]+)"'),  # quoted SSID
    re.compile(r"\b[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}\b"),  # BSSID / MAC
    re.compile(r"\b(?:home|bldg|fp|dev|node|cmp)-[0-9A-Za-z]+\b"),  # fleet identifiers
    re.compile(r"\bgw\b"),  # gateway witness
    re.compile(r"\bWPA[23]-(?:PSK|SAE|transition)\b"),  # security modes from the event
    re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b"),  # times
]
_NUMBER = re.compile(r"(?<![\w.])[-+]?\d+(?:\.\d+)?(?![\w])")
_NUMBER_FULL = re.compile(r"[-+]?\d+(?:\.\d+)?")


def protected_tokens(text: str) -> list[str]:
    """Identifiers and numbers in an English explanation that a translation must keep unchanged.

    Identifiers are taken first and blanked out, so the digits inside them (home-0042, a MAC
    address) are not checked again as loose numbers. Units are not checked: "dBm", "ppm", "%"
    and "s" may be written in the target language, but the number before them may not change.
    """
    tokens: list[str] = []
    work = text
    for pat in _TOKEN_PATTERNS:
        for m in pat.finditer(work):
            tokens.append(m.group(1) if m.groups() else m.group(0))
        work = pat.sub(" ", work)
    tokens.extend(m.group(0) for m in _NUMBER.finditer(work))
    seen: set[str] = set()
    return [t for t in tokens if not (t in seen or seen.add(t))]


def _present(token: str, translated: str) -> bool:
    if _NUMBER_FULL.fullmatch(token):
        return re.search(rf"(?<![\d.]){re.escape(token)}(?!\d|\.\d)", translated) is not None
    return token in translated


def missing_tokens(english: str, translated: str) -> list[str]:
    return [t for t in protected_tokens(english) if not _present(t, translated)]


# ---- explanation translation ------------------------------------------------------------


def _pieces(en: dict[str, Any]) -> list[tuple[str, int | None, str]]:
    out: list[tuple[str, int | None, str]] = [(f, None, en[f]) for f in TEXT_FIELDS if en.get(f)]
    for f in LIST_FIELDS:
        out.extend((f, i, s) for i, s in enumerate(en.get(f) or []) if s)
    return out


def _withheld(en: dict[str, Any], lang: str, reason: str) -> dict[str, Any]:
    return {
        **en,
        "lang": "en",
        "requested_lang": lang,
        "source": "template",
        "translation_withheld": True,
        "withheld_reason": reason,
        "template_version": explain.TEMPLATE_VERSION,
    }


def translate_explanation(en: dict[str, Any], lang: str, translator: Translator, store: Store) -> dict[str, Any]:
    """Translate an English explanation into `lang`, or return it in English with a withheld flag."""
    version = explain.TEMPLATE_VERSION
    cached = store.get_translation(en["event_id"], lang, version)
    if cached is not None:
        return cached

    target = MT_TARGET[lang]
    pieces = _pieces(en)
    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            translated = list(pool.map(lambda p: translator.translate(p[2], target), pieces))
    except TranslationError as exc:
        return _withheld(en, lang, f"Translation not available: {exc}.")  # transient: not cached

    missing: list[str] = []
    for (_, _, source), out in zip(pieces, translated):
        missing.extend(t for t in missing_tokens(source, out) if t not in missing)
    if missing:
        body = _withheld(
            en,
            lang,
            "Machine translation withheld: these values did not come through unchanged: " + ", ".join(missing) + ".",
        )
        store.put_translation(en["event_id"], lang, version, body)
        return body

    body = {**en, "evidence": list(en.get("evidence") or []), "steps": list(en.get("steps") or [])}
    for (field, idx, _), out in zip(pieces, translated):
        if idx is None:
            body[field] = out
        else:
            body[field][idx] = out
    body.update(
        {
            "lang": lang,
            "requested_lang": lang,
            "source": "machine_translation",
            "translated_from": "en",
            "provider": "sarvam",
            "translation_withheld": False,
            "withheld_reason": None,
            "template_version": version,
        }
    )
    store.put_translation(en["event_id"], lang, version, body)
    return body


def languages(machine_translation: bool) -> list[dict[str, str]]:
    return [
        {"code": c, "name": name, "native_name": native, "source": "template" if t is None else "machine_translation"}
        for c, name, native, t in LANGUAGES
        if t is None or machine_translation
    ]
