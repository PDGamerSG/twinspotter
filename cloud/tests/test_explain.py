"""Plain-language explanations built from the event's own fields by fixed templates."""

from __future__ import annotations

import re

import pytest

import factories as f
from twinspotter_cloud import explain

LANGS = ["en", "hi", "ta"]
DEVANAGARI = re.compile(r"[ऀ-ॿ]")
TAMIL = re.compile(r"[஀-௿]")
SECTIONS = ["title", "what_happened", "what_it_means", "what_to_do", "urgency"]

TWIN_ID = "7b0c2c4e-3a51-4c7e-9d50-0f3a5c1e8a01"
OPEN_TWIN_ID = "7b0c2c4e-3a51-4c7e-9d50-0f3a5c1e8a02"
DOWNGRADE_ID = "7b0c2c4e-3a51-4c7e-9d50-0f3a5c1e8a03"
READINESS_ID = "7b0c2c4e-3a51-4c7e-9d50-0f3a5c1e8a04"
HEARTBEAT_ID = "7b0c2c4e-3a51-4c7e-9d50-0f3a5c1e8a05"


def get(client, event_id, lang="en"):
    r = client.get(f"/v1/explain/{event_id}", params={"lang": lang})
    assert r.status_code == 200, r.text
    return r.json()


def text_of(e) -> str:
    parts = [e[s] for s in SECTIONS] + e["evidence"] + e["steps"] + e.get("check_notes", [])
    return "\n".join(parts)


def test_english_twin_explanation(seeded):
    e = get(seeded, TWIN_ID)
    assert e["lang"] == "en"
    assert e["event_type"] == "twin_detected"
    t = text_of(e)
    assert "Sharma_Home" in t
    assert "a4:91:b1:22:33:44" in t
    assert "same hardware address" in e["what_happened"]
    assert "1 of 2" in e["what_happened"]
    assert "node-1" in e["what_happened"]
    assert "97%" in e["what_it_means"]
    assert "2.2 s" in e["what_happened"]
    assert e["urgency"].startswith("Urgent")
    assert len(e["evidence"]) == 3
    assert e["evidence"][0] == (
        "node-1: Two sequence counters. Observed: two counters, gap 1873. Expected: one counter, gap <= 4."
    )


def test_notice_has_its_own_template(seeded):
    # Sample event 02: own BSSID, severity warning -> a notice, not an evil-twin alarm.
    e = get(seeded, OPEN_TWIN_ID)
    assert e["kind"] == "notice"
    assert e["title"] == "Same-name network to confirm"
    assert "Evil twin" not in e["title"]
    assert 'Another network with your network\'s name "ACT_Fibernet_5G" appeared nearby.' in e["what_happened"]
    assert "12:34:56:aa:bb:cc" in e["what_happened"]
    assert "not one of your access points" in e["what_happened"]
    assert "neighbour" in e["what_it_means"] and "copy" in e["what_it_means"]
    assert "asks for no password" in e["what_it_means"]
    assert "neighbour's" in e["what_to_do"] and "Do not join it" in e["what_to_do"]
    assert e["urgency"].startswith("Check soon")
    assert "Urgent" not in e["urgency"]


def test_alarm_twin_with_own_bssid_keeps_the_alarm_template():
    ev = f.twin(
        bssid_cloned=False,
        severity="critical",
        subject_bssid="9e:00:00:00:00:01",
        evidence=[{"check": "spoofed_deauth", "witness_id": "gw", "observed": "14 deauth frames from home BSSID",
                   "expected": "no deauth frames not sent by gw", "weight": 0.6},
                  {"check": "client_capture", "witness_id": "gw", "observed": "dev-aa11bb joined 9e:00:00:00:00:01",
                   "expected": "home clients join only home BSSIDs", "weight": 0.4}],
    )
    e = explain.explain_event(ev, "en")
    assert e["kind"] == "alarm"
    assert e["title"] == "Evil twin detected"
    assert e["urgency"].startswith("Urgent")
    assert e["evidence"][0].startswith("gw: Fake disconnect messages.")
    assert e["evidence"][1].startswith("gw: Your device joined the other network.")


NEW_CHECKS = ["new_same_ssid_bssid", "spoofed_deauth", "client_capture", "element_copy", "stronger_than_neighbours"]


@pytest.mark.parametrize("lang", LANGS)
def test_new_checks_have_labels_and_descriptions(lang):
    for c in NEW_CHECKS:
        assert explain.CHECK_NAMES[lang][c]
        assert explain.CHECK_DESCRIPTIONS[lang][c]
    assert set(explain.CHECK_DESCRIPTIONS[lang]) == set(explain.CHECK_DESCRIPTIONS["en"])
    assert set(explain.ACTION_NAMES[lang]) == set(explain.ACTION_NAMES["en"])
    assert "enable_transition_disable" in explain.ACTION_NAMES[lang]


@pytest.mark.parametrize("lang,script", [("hi", DEVANAGARI), ("ta", TAMIL)])
def test_check_notes_explain_new_checks_once_each(lang, script):
    ev = f.twin(
        bssid_cloned=False,
        severity="warning",
        evidence=[
            {"check": "new_same_ssid_bssid", "witness_id": "gw", "observed": "x", "expected": "y", "weight": 0.5},
            {"check": "new_same_ssid_bssid", "witness_id": "node-1", "observed": "x", "expected": "y", "weight": 0.3},
            {"check": "stronger_than_neighbours", "witness_id": "gw", "observed": "x", "expected": "y", "weight": 0.2},
        ],
    )
    for lng, scr in (("en", None), (lang, script)):
        e = explain.explain_event(ev, lng)
        assert len(e["check_notes"]) == 2
        assert e["check_notes"][0].startswith(explain.CHECK_NAMES[lng]["new_same_ssid_bssid"] + ": ")
        if scr:
            assert scr.search(e["check_notes"][0])
            assert scr.search(e["title"]) and scr.search(e["what_to_do"])


def test_old_checks_have_no_note():
    e = explain.explain_event(f.twin(), "en")
    assert e["check_notes"] == []


def test_transition_disable_step_is_localised():
    rr = f.readiness(plan=[{"step": 1, "action": "enable_transition_disable", "detail": "edge text"}])
    for lang, word in (("en", "Transition Disable"), ("hi", "ट्रांज़िशन डिसेबल"), ("ta", "டிரான்சிஷன் டிசேபி")):
        (step,) = explain.explain_event(rr, lang)["steps"]
        assert word in step and "edge text" not in step


def test_downgrade_mentions_client(seeded):
    e = get(seeded, DOWNGRADE_ID)
    assert "dev-3fa2c1" in e["what_happened"]
    assert "WPA2-PSK" in e["what_happened"]
    assert "dev-3fa2c1" in e["what_to_do"]


def test_readiness_explanation_lists_plan_steps(seeded):
    e = get(seeded, READINESS_ID)
    assert "62" in e["what_happened"]
    assert "1 of 3" in e["what_happened"]
    assert e["steps"] == [
        "1. Move legacy devices to a separate IoT network. Devices to move: 1.",
        "2. Require protected management frames (PMF) on the main network.",
        "3. Switch the main network to WPA3-only.",
    ]


def test_heartbeat_explanation(seeded):
    e = get(seeded, HEARTBEAT_ID)
    assert "182340" in e["what_happened"]
    assert "2.1%" in e["what_happened"]


@pytest.mark.parametrize("lang,script", [("hi", DEVANAGARI), ("ta", TAMIL)])
@pytest.mark.parametrize("event_id", [TWIN_ID, OPEN_TWIN_ID, DOWNGRADE_ID, READINESS_ID, HEARTBEAT_ID])
def test_hindi_and_tamil_use_their_script_and_keep_event_values(seeded, lang, script, event_id):
    e = get(seeded, event_id, lang)
    assert e["lang"] == lang
    for s in SECTIONS:
        assert script.search(e[s]), (s, e[s])
    en = get(seeded, event_id, "en")
    # every identifier quoted in English also appears in the other language
    identifiers = r"\b(?:dev|node|fp)-[0-9a-z]+|\bgw\b|[0-9a-f]{2}(?::[0-9a-f]{2}){5}|Sharma_Home|ACT_Fibernet_5G|WPA[23]-(?:PSK|SAE|transition)|\b\d+(?:\.\d+)?\b"
    tokens = re.findall(identifiers, text_of(en))
    assert tokens
    for token in tokens:
        assert token in text_of(e), (lang, token)
    assert len(e["evidence"]) == len(en["evidence"])
    assert len(e["steps"]) == len(en["steps"])


@pytest.mark.parametrize("lang", LANGS)
def test_no_placeholder_is_left_unfilled(seeded, sample_events, lang):
    for ev in sample_events:
        t = text_of(get(seeded, ev["event_id"], lang))
        assert "{" not in t and "}" not in t, t


def test_templates_have_the_same_keys_in_every_language():
    keys = {lang: set(explain.TEMPLATES[lang]) for lang in LANGS}
    assert keys["en"] == keys["hi"] == keys["ta"]
    checks = {lang: set(explain.CHECK_NAMES[lang]) for lang in LANGS}
    assert checks["en"] == checks["hi"] == checks["ta"]
    for lang in LANGS:
        for key, tmpl in explain.TEMPLATES[lang].items():
            assert set(re.findall(r"{(\w+)}", tmpl)) == set(re.findall(r"{(\w+)}", explain.TEMPLATES["en"][key])), (lang, key)


def test_unknown_check_and_unknown_plan_action_fall_back_to_event_text():
    ev = f.twin(evidence=[{"check": "new_check", "witness_id": "gw", "observed": "x", "expected": "y", "weight": 0.5}])
    e = explain.explain_event(ev, "hi")
    assert "new_check" in e["evidence"][0]
    rr = f.readiness(plan=[{"step": 1, "action": "update_firmware", "detail": "Update firmware on 2 cameras"}])
    e = explain.explain_event(rr, "ta")
    assert e["steps"] == ["1. Update firmware on 2 cameras"]


def test_explanation_is_a_pure_function_of_the_event():
    ev = f.twin(ssid="Alpha")
    a = explain.explain_event(ev, "en")
    assert a == explain.explain_event(ev, "en")
    ev2 = dict(ev, ssid="Beta")
    b = explain.explain_event(ev2, "en")
    assert "Beta" in b["what_happened"] and "Alpha" not in b["what_happened"]


def test_fields_used_are_reported(seeded):
    e = get(seeded, TWIN_ID)
    assert {"ssid", "subject_bssid", "bssid_cloned", "score", "evidence"} <= set(e["fields_used"])


def test_unknown_language_is_rejected(seeded):
    assert seeded.get(f"/v1/explain/{TWIN_ID}", params={"lang": "fr"}).status_code == 422


def test_unknown_event_is_404(seeded):
    assert seeded.get("/v1/explain/00000000-0000-4000-8000-000000000000").status_code == 404


def test_default_language_is_english(seeded):
    assert seeded.get(f"/v1/explain/{TWIN_ID}").json()["lang"] == "en"
