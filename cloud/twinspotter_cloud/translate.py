"""Machine translation of explanations into more Indian languages (Sarvam), with a safety check.

English, Hindi and Tamil come from fixed templates (`explain.py`). When SARVAM_API_KEY is set,
eight more languages are offered by translating the English template output with Sarvam's
`/translate` API. Every identifier and number in the English text must come through unchanged;
if any is missing or altered the English text is returned instead, flagged as withheld.
Results are cached in SQLite by event, language, template version and masking version.

Identifiers are not sent to the translator as they are. A translation engine treats `node-1` or a
MAC address as words and may transliterate or re-punctuate them, so each protected token is first
replaced by an opaque placeholder, the masked text is translated, and the originals are put back.
The identifier check then runs on the restored text as the final guard (see `_translate_piece`).

Sarvam's `/translate` endpoint has no option to protect spans of the input
(https://docs.sarvam.ai/api-reference-docs/text/translate, checked 2026-12-11). The two options
that bear on this are used or left at their safe defaults: `numerals_format="international"`
keeps digits as 0-9, and `output_script` (transliteration of the output) is left unset because
sarvam-translate:v1 does not support it, so no transliteration is applied.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Protocol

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
LIST_FIELDS = ("evidence", "steps", "check_notes")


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


# ---- masking ----------------------------------------------------------------------------
#
# Placeholder styles, tried in order for each piece of text:
#
# 1. Letters: `ZQXAA`, `ZQXAB`, ... Five upper-case Latin letters, fixed width. No digits, so
#    numeral conversion cannot touch them; no hyphen, colon or quote, so they are not split or
#    re-punctuated the way `node-1` or a MAC address is; a meaningless capitalised word, so the
#    engine keeps it as a name or acronym rather than translating it. The risk is transliteration
#    into the target script.
# 2. Brackets: `[[1]]`, `[[2]]`, ... Used only for a piece whose letter placeholders did not all
#    come back exactly once. It fails in the opposite way: no Latin letters to transliterate, and
#    digits are protected by `numerals_format="international"`.
#
# If a piece fails with both styles the explanation is withheld, as when the check fails.

MASK_VERSION = "mask-1"  # part of the cache key: results made before masking are not reused

_LETTERS = "ABCDEFGHIJKLMNOPRSTUVWY"  # no Q, X or Z after the prefix


def _letter_placeholder(i: int) -> str:
    n = len(_LETTERS)
    return "ZQX" + _LETTERS[i // n] + _LETTERS[i % n]


def _bracket_placeholder(i: int) -> str:
    return f"[[{i + 1}]]"


# (make placeholder i, pattern that finds any placeholder of the style, normalise a found one)
_STYLES: list[tuple[Callable[[int], str], re.Pattern[str], Callable[[re.Match[str]], str]]] = [
    (_letter_placeholder, re.compile(r"(?<![A-Za-z])ZQX[A-Z]{2}(?![A-Za-z])"), lambda m: m.group(0)),
    (_bracket_placeholder, re.compile(r"\[\[\s*(\d+)\s*\]\]"), lambda m: f"[[{m.group(1)}]]"),
]


def _token_spans(text: str) -> list[tuple[int, int]]:
    """Spans of the protected tokens in `text`, found the same way as `protected_tokens`.

    Each match is blanked with spaces of the same length, so later patterns do not see digits
    inside identifiers and offsets stay valid. A quoted SSID is masked with its quotes.
    """
    spans: list[tuple[int, int]] = []
    work = text
    for pat in [*_TOKEN_PATTERNS, _NUMBER]:
        for m in pat.finditer(work):
            spans.append(m.span())
        work = pat.sub(lambda m: " " * len(m.group(0)), work)
    return sorted(spans)


def mask(text: str, style: int = 0) -> tuple[str, dict[str, str]] | None:
    """Replace every protected token with a placeholder; returns (masked text, placeholder -> original).

    None if the text already contains something that looks like a placeholder of this style.
    """
    make, pattern, _ = _STYLES[style]
    spans = _token_spans(text)
    if pattern.search(text) or len(spans) > len(_LETTERS) ** 2:
        return None
    out: list[str] = []
    originals: dict[str, str] = {}
    pos = 0
    for i, (a, b) in enumerate(spans):
        ph = make(i)
        originals[ph] = text[a:b]
        out.append(text[pos:a])
        out.append(ph)
        pos = b
    out.append(text[pos:])
    return "".join(out), originals


def unmask(translated: str, originals: dict[str, str], style: int = 0) -> str | None:
    """Put the originals back. None unless every placeholder appears exactly once and no others do."""
    _, pattern, norm = _STYLES[style]
    found = [norm(m) for m in pattern.finditer(translated)]
    if sorted(found) != sorted(originals):
        return None
    return pattern.sub(lambda m: originals[norm(m)], translated)


def _lost(translated: str, originals: dict[str, str], style: int) -> list[str]:
    """Protected tokens whose placeholder is missing or repeated in `translated` (all, if none is)."""
    _, pattern, norm = _STYLES[style]
    found = [norm(m) for m in pattern.finditer(translated)]
    bad = [o for ph, o in originals.items() if found.count(ph) != 1] or list(originals.values())
    out: list[str] = []
    for o in bad:
        for t in protected_tokens(o) or [o]:
            if t not in out:
                out.append(t)
    return out


class _PieceFailed(Exception):
    def __init__(self, tokens: list[str]):
        super().__init__(", ".join(tokens))
        self.tokens = tokens


def _translate_piece(text: str, target: str, translator: Translator) -> str:
    """Translate one piece with its identifiers masked, retrying once with the bracket placeholders.

    Raises _PieceFailed with the identifiers that did not come through. The identifier check on
    the restored text runs whatever happened before it, as the final guard.
    """
    out: str | None = None
    lost: list[str] = []
    masked_once = False
    for style in range(len(_STYLES)):
        masked = mask(text, style)
        if masked is None:
            continue
        masked_text, originals = masked
        if not originals:
            out = translator.translate(text, target)
            break
        masked_once = True
        reply = translator.translate(masked_text, target)
        out = unmask(reply, originals, style)
        if out is not None:
            break
        lost = _lost(reply, originals, style)
    if out is None:
        if masked_once:
            raise _PieceFailed(lost)
        out = translator.translate(text, target)  # no usable placeholder style; the check below decides
    missing = missing_tokens(text, out)
    if missing:
        raise _PieceFailed(missing)
    return out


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
    cache_version = f"{version}+{MASK_VERSION}"
    cached = store.get_translation(en["event_id"], lang, cache_version)
    if cached is not None:
        return cached

    target = MT_TARGET[lang]
    pieces = _pieces(en)

    def one(piece: tuple[str, int | None, str]) -> str | list[str]:
        try:
            return _translate_piece(piece[2], target, translator)
        except _PieceFailed as failed:
            return failed.tokens

    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(one, pieces))
    except TranslationError as exc:
        return _withheld(en, lang, f"Translation not available: {exc}.")  # transient: not cached

    missing: list[str] = []
    for res in results:
        if isinstance(res, list):
            missing.extend(t for t in res if t not in missing)
    translated = [r for r in results if isinstance(r, str)]
    if missing:
        body = _withheld(
            en,
            lang,
            "Machine translation withheld: these values did not come through unchanged: " + ", ".join(missing) + ".",
        )
        store.put_translation(en["event_id"], lang, cache_version, body)
        return body

    body = {**en, **{f: list(en.get(f) or []) for f in LIST_FIELDS}}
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
            "masking": MASK_VERSION,
        }
    )
    store.put_translation(en["event_id"], lang, cache_version, body)
    return body


def languages(machine_translation: bool) -> list[dict[str, str]]:
    return [
        {"code": c, "name": name, "native_name": native, "source": "template" if t is None else "machine_translation"}
        for c, name, native, t in LANGUAGES
        if t is None or machine_translation
    ]
