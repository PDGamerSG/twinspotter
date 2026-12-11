"""Machine-translated explanations: language list, identifier safety check, cache."""

from __future__ import annotations

import json
import re

import httpx2
import pytest
from fastapi.testclient import TestClient

from fakes import FakeTranslator
from twinspotter_cloud import explain, translate
from twinspotter_cloud.api import create_app

TWIN_ID = "7b0c2c4e-3a51-4c7e-9d50-0f3a5c1e8a01"
READINESS_ID = "7b0c2c4e-3a51-4c7e-9d50-0f3a5c1e8a04"
MT_LANGS = {"bn", "te", "mr", "kn", "ml", "gu", "pa", "or"}
SECTIONS = ["title", "what_happened", "what_it_means", "what_to_do", "urgency"]


@pytest.fixture
def seeded_store(store, sample_events):
    store.ingest(sample_events)
    return store


def app(store, translator=None):
    return TestClient(create_app(store, translator=translator))


def english(client, event_id=TWIN_ID):
    return client.get(f"/v1/explain/{event_id}", params={"lang": "en"}).json()


# ---- language list ----------------------------------------------------------------------


def test_languages_without_key(seeded_store, monkeypatch):
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    client = app(seeded_store)
    body = client.get("/v1/explain/languages").json()
    assert body["machine_translation_enabled"] is False
    assert [l["code"] for l in body["languages"]] == ["en", "hi", "ta"]
    assert {l["source"] for l in body["languages"]} == {"template"}
    r = client.get(f"/v1/explain/{TWIN_ID}", params={"lang": "bn"})
    assert r.status_code == 422
    assert "SARVAM_API_KEY" in r.json()["detail"]


def test_languages_with_translator(seeded_store):
    body = app(seeded_store, FakeTranslator()).get("/v1/explain/languages").json()
    assert body["machine_translation_enabled"] is True
    by_code = {l["code"]: l for l in body["languages"]}
    assert set(by_code) == {"en", "hi", "ta"} | MT_LANGS
    assert by_code["hi"]["source"] == "template"
    assert by_code["bn"]["source"] == "machine_translation"
    assert by_code["bn"]["native_name"] == "বাংলা"
    assert by_code["or"]["name"] == "Odia"


def test_key_in_environment_enables_machine_translation(seeded_store, monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "test-key-not-real")
    body = app(seeded_store).get("/v1/explain/languages").json()
    assert body["machine_translation_enabled"] is True


def test_template_languages_never_call_the_translator(seeded_store):
    fake = FakeTranslator()
    client = app(seeded_store, fake)
    for lang in ("en", "hi", "ta"):
        e = client.get(f"/v1/explain/{TWIN_ID}", params={"lang": lang}).json()
        assert e["source"] == "template"
        assert e["translation_withheld"] is False
    assert fake.calls == []


def test_unknown_language_still_rejected(seeded_store):
    assert app(seeded_store, FakeTranslator()).get(f"/v1/explain/{TWIN_ID}", params={"lang": "fr"}).status_code == 422


# ---- translation and safety check -------------------------------------------------------


def test_translation_passes_the_identifier_check(seeded_store):
    fake = FakeTranslator()
    client = app(seeded_store, fake)
    en = english(client)
    e = client.get(f"/v1/explain/{TWIN_ID}", params={"lang": "bn"}).json()
    assert e["source"] == "machine_translation"
    assert e["lang"] == "bn"
    assert e["requested_lang"] == "bn"
    assert e["translated_from"] == "en"
    assert e["translation_withheld"] is False
    for s in SECTIONS:
        assert e[s] == f"[bn-IN] {en[s]}"
    assert e["evidence"] == [f"[bn-IN] {line}" for line in en["evidence"]]
    assert {target for _, target in fake.calls} == {"bn-IN"}
    assert e["fields_used"] == en["fields_used"]


def test_readiness_steps_are_translated(seeded_store):
    client = app(seeded_store, FakeTranslator())
    en = english(client, READINESS_ID)
    e = client.get(f"/v1/explain/{READINESS_ID}", params={"lang": "or"}).json()
    assert e["steps"] == [f"[od-IN] {s}" for s in en["steps"]]


def _all_english(en):
    return " ".join([en[s] for s in SECTIONS] + en["evidence"] + en["steps"])


@pytest.mark.parametrize(
    "mangle,missing",
    [
        (lambda t: t.replace("a4:91:b1:22:33:44", "a4-91-b1-22-33-44"), "a4:91:b1:22:33:44"),
        (lambda t: t.replace("fp-9c41d2a7", "fingerprint"), "fp-9c41d2a7"),
        (lambda t: t.replace("97%", "ninety-seven percent"), "97"),
        (lambda t: t.replace("-48 dBm", "48 dBm"), "-48"),
        (lambda t: t.replace("2.2", "२.२"), "2.2"),
        (lambda t: t.replace("Sharma_Home", "Sharma Home"), "Sharma_Home"),
        (lambda t: t.replace("node-1", "node one"), "node-1"),
    ],
)
def test_identifier_check_catches_altered_values(seeded_store, mangle, missing):
    text = _all_english(english(app(seeded_store, FakeTranslator())))
    assert translate.missing_tokens(text, text) == []
    assert missing in translate.missing_tokens(text, mangle(text))


def _assert_withheld(e, en, lang):
    assert e["translation_withheld"] is True
    assert e["source"] == "template"
    assert e["lang"] == "en"
    assert e["requested_lang"] == lang
    for s in SECTIONS + ["evidence", "steps"]:
        assert e[s] == en[s]


def test_check_still_withholds_after_placeholders_are_restored(seeded_store):
    # Every placeholder comes back exactly once, but a digit is glued to one: restoring gives
    # "970%" and the final check refuses it.
    fake = FakeTranslator(lambda t, target: re.sub(r"(ZQX[A-Z]{2})%", r"\g<1>0%", f"[x] {t}"))
    client = app(seeded_store, fake)
    en = english(client)
    e = client.get(f"/v1/explain/{TWIN_ID}", params={"lang": "te"}).json()
    _assert_withheld(e, en, "te")
    assert "97" in e["withheld_reason"]


# ---- masking ----------------------------------------------------------------------------

NOISY = (
    'Network "Sharma_Home" at a4:91:b1:22:33:44 heard by node-1, node-2 and gw (1 of 3). '
    "Fingerprint fp-9c41d2a7 on dev-77 in home-0042, bldg-12, campaign cmp-5. WPA2-PSK and "
    "WPA3-SAE. At 10:15:02 it read -48 dBm, +11.9 ppm +/- 0.5, 97%."
)
DEVANAGARI_DIGITS = str.maketrans("0123456789", "०१२३४५६७८९")


def _hyphen_mangler(t, target):
    """Translates hyphenated identifiers the way the live service did: node-1 becomes नोड-1."""
    t = re.sub(r"\bnode-", "नोड-", t)
    t = re.sub(r"\bhome-", "होम-", t)
    return f"[x] {t}"


def _digit_transliterator(t, target):
    return f"[x] {t}".translate(DEVANAGARI_DIGITS)


def test_mask_round_trips_exactly_and_hides_every_protected_token():
    for style in range(len(translate._STYLES)):
        masked, originals = translate.mask(NOISY, style)
        assert len(originals) == len(translate.protected_tokens(NOISY))  # each appears once in NOISY
        assert set(originals.values()) >= {'"Sharma_Home"', "a4:91:b1:22:33:44", "node-1", "gw", "-48", "10:15:02"}
        assert translate.unmask(masked, originals, style) == NOISY
    masked, _ = translate.mask(NOISY, 0)
    assert translate.protected_tokens(masked) == []


def test_unmask_refuses_missing_duplicated_or_unknown_placeholders():
    masked, originals = translate.mask("node-1 heard node-2", 0)
    assert masked == "ZQXAA heard ZQXAB"
    assert translate.unmask("ZQXAB ने ZQXAA सुना", originals) == "node-2 ने node-1 सुना"
    assert translate.unmask("ZQXAA ने सुना", originals) is None
    assert translate.unmask("ZQXAA ZQXAA ने ZQXAB सुना", originals) is None
    assert translate.unmask("ZQXAA ZQXAC ने ZQXAB सुना", originals) is None
    assert translate.unmask("ZQXAAB ने ZQXAB सुना", originals) is None  # not a placeholder any more
    masked, originals = translate.mask("node-1 heard node-2", 1)
    assert masked == "[[1]] heard [[2]]"
    assert translate.unmask("[[ 2 ]] ने [[1]] सुना", originals, 1) == "node-2 ने node-1 सुना"


def test_mask_skips_a_style_whose_placeholders_already_appear_in_the_text():
    assert translate.mask("see ZQXAA and node-1", 0) is None
    assert translate.mask("see [[1]] and node-1", 1) is None


@pytest.mark.parametrize("fn", [_hyphen_mangler, _digit_transliterator, lambda t, target: f"[x] {t}"])
def test_masked_translation_keeps_identifiers_exactly(seeded_store, fn):
    # Without masking each of these would be withheld (or, for the well-behaved one, pass).
    fake = FakeTranslator(fn)
    client = app(seeded_store, fake)
    en = english(client)
    e = client.get(f"/v1/explain/{TWIN_ID}", params={"lang": "bn"}).json()
    assert e["translation_withheld"] is False, e["withheld_reason"]
    assert e["source"] == "machine_translation"
    assert e["masking"] == translate.MASK_VERSION
    for s in SECTIONS:
        assert e[s] == f"[x] {en[s]}"
    assert e["evidence"] == [f"[x] {line}" for line in en["evidence"]]
    # The translator never saw an identifier or a number, and only the first placeholder style was used.
    sent = " ".join(text for text, _ in fake.calls)
    for token in ["node-1", "a4:91:b1:22:33:44", "fp-9c41d2a7", "Sharma_Home", "97", "-48"]:
        assert token not in sent
    assert "[[" not in sent


def test_unmasked_text_would_have_been_withheld_by_these_translators(seeded_store):
    text = _all_english(english(app(seeded_store, FakeTranslator())))
    assert "node-1" in translate.missing_tokens(text, _hyphen_mangler(text, "bn-IN"))
    assert "97" in translate.missing_tokens(text, _digit_transliterator(text, "bn-IN"))


def _drop_first(pattern):
    return lambda t, target: re.sub(pattern, "", f"[x] {t}", count=1)


def _double_first(pattern):
    return lambda t, target: re.sub(pattern, lambda m: m.group(0) + " " + m.group(0), f"[x] {t}", count=1)


LETTER = r"ZQX[A-Z]{2}"
BRACKET = r"\[\[\d+\]\]"


@pytest.mark.parametrize("fn", [_drop_first(LETTER), _double_first(LETTER)])
def test_missing_or_duplicated_placeholder_retries_with_brackets(seeded_store, fn):
    fake = FakeTranslator(fn)
    client = app(seeded_store, fake)
    en = english(client)
    e = client.get(f"/v1/explain/{TWIN_ID}", params={"lang": "pa"}).json()
    assert e["translation_withheld"] is False, e["withheld_reason"]
    assert e["what_happened"] == f"[x] {en['what_happened']}"
    assert e["evidence"] == [f"[x] {line}" for line in en["evidence"]]
    retries = [text for text, _ in fake.calls if "[[" in text]
    pieces_with_tokens = [t for *_, t in translate._pieces(en) if translate.protected_tokens(t)]
    assert len(retries) == len(pieces_with_tokens)  # one retry per piece, and only for those


@pytest.mark.parametrize(
    "fn",
    [
        _drop_first(f"{LETTER}|{BRACKET}"),
        _double_first(f"{LETTER}|{BRACKET}"),
        lambda t, target: _drop_first(LETTER)(t, target).translate(DEVANAGARI_DIGITS),
    ],
    ids=["dropped-twice", "duplicated-twice", "dropped-then-digits"],
)
def test_piece_failing_with_both_styles_is_withheld(seeded_store, fn):
    fake = FakeTranslator(fn)
    client = app(seeded_store, fake)
    en = english(client)
    e = client.get(f"/v1/explain/{TWIN_ID}", params={"lang": "gu"}).json()
    _assert_withheld(e, en, "gu")
    assert e["withheld_reason"].startswith("Machine translation withheld: these values did not come through unchanged:")
    # each piece is tried at most twice
    assert len(fake.calls) <= 2 * len(translate._pieces(en))


def test_old_cached_withheld_result_is_not_reused(seeded_store):
    stale = {"event_id": TWIN_ID, "translation_withheld": True, "withheld_reason": "old"}
    seeded_store.put_translation(TWIN_ID, "bn", explain.TEMPLATE_VERSION, stale)
    e = app(seeded_store, FakeTranslator()).get(f"/v1/explain/{TWIN_ID}", params={"lang": "bn"}).json()
    assert e["translation_withheld"] is False


def test_translator_failure_returns_english_and_is_not_cached(seeded_store):
    def boom(t, target):
        raise translate.TranslationError("service unavailable")

    fake = FakeTranslator(boom)
    client = app(seeded_store, fake)
    e = client.get(f"/v1/explain/{TWIN_ID}", params={"lang": "mr"}).json()
    assert e["translation_withheld"] is True
    assert "unavailable" in e["withheld_reason"]
    n = len(fake.calls)
    client.get(f"/v1/explain/{TWIN_ID}", params={"lang": "mr"})
    assert len(fake.calls) > n  # retried, because a failure is not cached


# ---- cache ------------------------------------------------------------------------------


def test_translations_are_cached_by_event_language_and_template_version(seeded_store, monkeypatch):
    fake = FakeTranslator()
    client = app(seeded_store, fake)
    first = client.get(f"/v1/explain/{TWIN_ID}", params={"lang": "kn"}).json()
    n = len(fake.calls)
    assert n > 0
    again = client.get(f"/v1/explain/{TWIN_ID}", params={"lang": "kn"}).json()
    assert again == first
    assert len(fake.calls) == n

    # Survives a new app on the same database.
    app(seeded_store, fake).get(f"/v1/explain/{TWIN_ID}", params={"lang": "kn"})
    assert len(fake.calls) == n

    # Another language is a separate entry.
    client.get(f"/v1/explain/{TWIN_ID}", params={"lang": "ml"})
    assert len(fake.calls) > n
    m = len(fake.calls)

    # A template change invalidates the entry.
    monkeypatch.setattr(explain, "TEMPLATE_VERSION", "changed")
    client.get(f"/v1/explain/{TWIN_ID}", params={"lang": "kn"})
    assert len(fake.calls) > m


def test_withheld_result_is_cached_so_a_bad_translation_is_not_paid_for_twice(seeded_store):
    fake = FakeTranslator(lambda t, target: "nothing kept")
    client = app(seeded_store, fake)
    client.get(f"/v1/explain/{TWIN_ID}", params={"lang": "gu"})
    n = len(fake.calls)
    e = client.get(f"/v1/explain/{TWIN_ID}", params={"lang": "gu"}).json()
    assert e["translation_withheld"] is True
    assert len(fake.calls) == n


def test_template_version_tracks_english_templates():
    v = explain.template_version()
    assert v == explain.TEMPLATE_VERSION
    assert len(v) >= 8


# ---- protected tokens -------------------------------------------------------------------


def test_protected_tokens():
    s = (
        'A transmitter copied your Wi-Fi network "Sharma_Home". It used the same hardware address as your '
        "access point (a4:91:b1:22:33:44). Witnesses that heard it: 1 of 2 (node-1). Radio fingerprint: "
        "fp-9c41d2a7. Time to detect: 2.2 s. Confidence: 97%. node-1: Signal. Observed: -48 dBm and -71 dBm "
        "interleaved. Expected: +11.9 ppm +/- 0.5. Home home-0042 at 10:15. Offers WPA2-PSK security."
    )
    tokens = translate.protected_tokens(s)
    for t in ["Sharma_Home", "a4:91:b1:22:33:44", "node-1", "fp-9c41d2a7", "2.2", "97", "-48", "-71",
              "+11.9", "0.5", "home-0042", "10:15", "WPA2-PSK", "1", "2"]:
        assert t in tokens, t
    # Digits inside identifiers are not checked twice as loose numbers.
    assert "0042" not in tokens and "9" not in tokens


def test_missing_tokens_respects_number_boundaries():
    assert translate.missing_tokens("score 97", "स्कोर 197") == ["97"]
    assert translate.missing_tokens("score 97", "स्कोर 97।") == []
    assert translate.missing_tokens("at -48 dBm", "at 48 dBm") == ["-48"]


# ---- Sarvam client request shape (mocked transport) -------------------------------------


def test_sarvam_client_request_shape():
    seen = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("api-subscription-key")
        seen["body"] = json.loads(request.content)
        return httpx2.Response(200, json={"request_id": "r1", "translated_text": "অনুবাদ", "source_language_code": "en-IN"})

    client = translate.SarvamTranslator("test-key", http=httpx2.Client(transport=httpx2.MockTransport(handler)))
    assert client.translate("Hello", "bn-IN") == "অনুবাদ"
    assert seen["url"] == "https://api.sarvam.ai/translate"
    assert seen["key"] == "test-key"
    assert seen["body"] == {
        "input": "Hello",
        "source_language_code": "en-IN",
        "target_language_code": "bn-IN",
        "model": "sarvam-translate:v1",
        "mode": "formal",
        "numerals_format": "international",
    }


def test_sarvam_client_errors_become_translation_errors():
    def handler(request):
        return httpx2.Response(429, json={"error": "rate limited"})

    client = translate.SarvamTranslator("k", http=httpx2.Client(transport=httpx2.MockTransport(handler)))
    with pytest.raises(translate.TranslationError):
        client.translate("Hello", "bn-IN")


def test_sarvam_client_rejects_overlong_input():
    client = translate.SarvamTranslator("k", http=httpx2.Client(transport=httpx2.MockTransport(lambda r: httpx2.Response(500))))
    with pytest.raises(translate.TranslationError):
        client.translate("x" * 2001, "bn-IN")
