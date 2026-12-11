"""Machine-translated explanations: language list, identifier safety check, cache."""

from __future__ import annotations

import json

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
def test_altered_identifier_withholds_the_translation(seeded_store, mangle, missing):
    fake = FakeTranslator(lambda t, target: mangle(f"[x] {t}"))
    client = app(seeded_store, fake)
    en = english(client)
    e = client.get(f"/v1/explain/{TWIN_ID}", params={"lang": "te"}).json()
    assert e["translation_withheld"] is True
    assert e["source"] == "template"
    assert e["lang"] == "en"
    assert e["requested_lang"] == "te"
    assert missing in e["withheld_reason"]
    for s in SECTIONS + ["evidence", "steps"]:
        assert e[s] == en[s]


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
