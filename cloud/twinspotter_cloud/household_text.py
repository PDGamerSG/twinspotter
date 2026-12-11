"""Household-facing strings: the SMS-length message and the one-screen page, in English, Hindi and Tamil.

Kept apart from `explain.py` (the operator-facing explanations). Fixed templates, no model call. Values in
`{braces}` are filled from the notice: only the network name (`ssid`) and the link. No address, building,
home id, BSSID or neighbour's name ever goes into these strings.

Every Hindi and Tamil string here awaits a check by a native speaker (see `cloud/README.md`,
"Household confirmation strings").

SMS limits. English must fit one GSM-7 segment (160 characters). Hindi and Tamil need UCS-2, where one
segment holds 70 characters and a concatenated message 67 per segment; the limit used is three segments,
201 UTF-16 code units. A network name too long for the limit is shortened with "..." rather than dropping
the link.
"""

from __future__ import annotations

import re
from typing import Any

LANGS = ("en", "hi", "ta")
ANSWERS = ("yes_known", "no_not_ours", "not_sure")

SMS_LIMITS = {"en": 160, "hi": 201, "ta": 201}

SMS: dict[str, str] = {
    "en": "Wi-Fi check: new network \"{ssid}\" near you. Yours or a neighbour's? Answer: {link}",
    "hi": "वाई-फ़ाई जाँच: आपके पास \"{ssid}\" नाम का नया नेटवर्क दिखा। क्या यह आपका या पड़ोसी का है? जवाब दें: {link}",
    "ta": "வைஃபை சரிபார்ப்பு: உங்கள் அருகே \"{ssid}\" என்ற புதிய நெட்வொர்க் தோன்றியது. இது உங்களுடையதா, அண்டை வீட்டாருடையதா? பதில்: {link}",
}

# Page strings. `safety` is a list; the others are single strings. `{ssid}` appears only in `question`.
TEXTS: dict[str, dict[str, Any]] = {
    "en": {
        "title": "Wi-Fi check",
        "question": "Did you or a neighbour set up a new Wi-Fi network called \"{ssid}\"?",
        "context": "Your home Wi-Fi saw a new network with the same name as yours. Usually it is a neighbour's new router. Sometimes it is a copy set up to trick your devices.",
        "answer.yes_known": "Yes, it's ours or a neighbour's",
        "answer.no_not_ours": "No, I don't know it",
        "answer.not_sure": "Not sure",
        "safety_title": "Stay safe",
        "safety": [
            "Don't join a Wi-Fi network you don't recognise.",
            "Never type your Wi-Fi password on a page that asks for it. This page will never ask.",
            "Your devices should only join the network they already know.",
        ],
        "result.allowlisted": "Thank you. It is now marked as known, so you will not be asked about it again.",
        "result.alarm_overrides": "Thank you. This network has already set off an alarm at your home, so it cannot be marked as known. Your internet provider will look into it. Do not join it.",
        "result.flagged": "Thank you. We have passed this to your internet provider to check. Do not join it.",
        "result.recorded": "Thank you. Nothing changes for now. Do not join it. If you find out, you can answer again from this link.",
        "result.already_closed": "Thank you. Your internet provider has already dealt with this network.",
        "alarm_note": "This network has set off an alarm at your home. Do not join it. A \"yes\" cannot mark it as known.",
        "you_answered": "You answered: {answer}",
        "expires": "This link works until {when} UTC.",
        "privacy": "This page asks for no personal details and needs no login.",
        "demo": "Demo with simulated data. No message was sent.",
        "language": "Language",
        "error.expired": "This link has expired. Ask your internet provider for a new one if you still need to answer.",
        "error.unknown": "This link is not valid. It may have been replaced by a newer one.",
        "error.gone": "This network is no longer in your provider's records. There is nothing to answer.",
    },
    "hi": {
        "title": "वाई-फ़ाई जाँच",
        "question": "क्या आपने या किसी पड़ोसी ने \"{ssid}\" नाम का नया वाई-फ़ाई नेटवर्क लगाया है?",
        "context": "आपके घर के वाई-फ़ाई ने आपके नेटवर्क के नाम वाला एक नया नेटवर्क देखा। ज़्यादातर यह किसी पड़ोसी का नया राउटर होता है। कभी-कभी यह आपके उपकरणों को धोखा देने के लिए बनाई गई नकल होती है।",
        "answer.yes_known": "हाँ, यह हमारा या किसी पड़ोसी का है",
        "answer.no_not_ours": "नहीं, मुझे इसके बारे में नहीं पता",
        "answer.not_sure": "पक्का नहीं पता",
        "safety_title": "सुरक्षित रहें",
        "safety": [
            "जिस वाई-फ़ाई नेटवर्क को आप नहीं पहचानते, उससे न जुड़ें।",
            "किसी भी पेज पर अपना वाई-फ़ाई पासवर्ड न डालें। यह पेज कभी पासवर्ड नहीं माँगेगा।",
            "आपके उपकरण सिर्फ़ उसी नेटवर्क से जुड़ें जो उनमें पहले से सेव है।",
        ],
        "result.allowlisted": "धन्यवाद। इसे अब जाना-पहचाना नेटवर्क चिह्नित कर दिया गया है, इसलिए इसके बारे में फिर नहीं पूछा जाएगा।",
        "result.alarm_overrides": "धन्यवाद। यह नेटवर्क आपके घर पर पहले ही अलार्म दे चुका है, इसलिए इसे जाना-पहचाना नहीं माना जा सकता। आपका इंटरनेट प्रदाता इसकी जाँच करेगा। इससे न जुड़ें।",
        "result.flagged": "धन्यवाद। हमने इसे जाँच के लिए आपके इंटरनेट प्रदाता को भेज दिया है। इससे न जुड़ें।",
        "result.recorded": "धन्यवाद। अभी कुछ नहीं बदला है। इससे न जुड़ें। पता चलने पर आप इसी लिंक से फिर जवाब दे सकते हैं।",
        "result.already_closed": "धन्यवाद। आपका इंटरनेट प्रदाता इस नेटवर्क पर पहले ही कार्रवाई कर चुका है।",
        "alarm_note": "इस नेटवर्क ने आपके घर पर अलार्म दिया है। इससे न जुड़ें। \"हाँ\" कहने से इसे जाना-पहचाना नहीं माना जाएगा।",
        "you_answered": "आपका जवाब: {answer}",
        "expires": "यह लिंक {when} UTC तक काम करेगा।",
        "privacy": "यह पेज आपकी कोई निजी जानकारी नहीं माँगता और इसके लिए लॉग-इन की ज़रूरत नहीं है।",
        "demo": "सिम्युलेटेड डेटा वाला डेमो। कोई संदेश नहीं भेजा गया।",
        "language": "भाषा",
        "error.expired": "इस लिंक की समय-सीमा खत्म हो गई है। अगर आपको अभी भी जवाब देना है, तो अपने इंटरनेट प्रदाता से नया लिंक माँगें।",
        "error.unknown": "यह लिंक मान्य नहीं है। हो सकता है इसकी जगह नया लिंक भेजा गया हो।",
        "error.gone": "यह नेटवर्क अब आपके प्रदाता के रिकॉर्ड में नहीं है। जवाब देने के लिए कुछ नहीं है।",
    },
    "ta": {
        "title": "வைஃபை சரிபார்ப்பு",
        "question": "\"{ssid}\" என்ற புதிய வைஃபை நெட்வொர்க்கை நீங்களோ அண்டை வீட்டாரோ அமைத்தீர்களா?",
        "context": "உங்கள் வீட்டு வைஃபை, உங்கள் நெட்வொர்க்கின் அதே பெயரில் ஒரு புதிய நெட்வொர்க்கைக் கண்டது. பெரும்பாலும் இது அண்டை வீட்டாரின் புதிய ரூட்டர். சில நேரங்களில் இது உங்கள் சாதனங்களை ஏமாற்ற அமைக்கப்பட்ட நகல்.",
        "answer.yes_known": "ஆம், இது எங்களுடையது அல்லது அண்டை வீட்டாருடையது",
        "answer.no_not_ours": "இல்லை, எனக்கு இது தெரியாது",
        "answer.not_sure": "உறுதியாகத் தெரியவில்லை",
        "safety_title": "பாதுகாப்பாக இருங்கள்",
        "safety": [
            "உங்களுக்குத் தெரியாத வைஃபை நெட்வொர்க்கில் இணைய வேண்டாம்.",
            "எந்தப் பக்கத்திலும் உங்கள் வைஃபை கடவுச்சொல்லை உள்ளிட வேண்டாம். இந்தப் பக்கம் ஒருபோதும் கடவுச்சொல் கேட்காது.",
            "உங்கள் சாதனங்கள் ஏற்கெனவே சேமித்த நெட்வொர்க்கில் மட்டும் இணையட்டும்.",
        ],
        "result.allowlisted": "நன்றி. இது இப்போது தெரிந்த நெட்வொர்க் எனக் குறிக்கப்பட்டது, எனவே இதைப் பற்றி மீண்டும் கேட்க மாட்டோம்.",
        "result.alarm_overrides": "நன்றி. இந்த நெட்வொர்க் ஏற்கெனவே உங்கள் வீட்டில் எச்சரிக்கையை எழுப்பியுள்ளது, எனவே இதைத் தெரிந்த நெட்வொர்க் எனக் குறிக்க முடியாது. உங்கள் இணைய சேவை வழங்குநர் இதைச் சரிபார்ப்பார். இதில் இணைய வேண்டாம்.",
        "result.flagged": "நன்றி. இதைச் சரிபார்க்க உங்கள் இணைய சேவை வழங்குநருக்கு அனுப்பியுள்ளோம். இதில் இணைய வேண்டாம்.",
        "result.recorded": "நன்றி. இப்போதைக்கு எதுவும் மாறவில்லை. இதில் இணைய வேண்டாம். தெரிந்தால், இதே இணைப்பிலிருந்து மீண்டும் பதில் அளிக்கலாம்.",
        "result.already_closed": "நன்றி. உங்கள் இணைய சேவை வழங்குநர் இந்த நெட்வொர்க்கைப் பற்றி ஏற்கெனவே நடவடிக்கை எடுத்துவிட்டார்.",
        "alarm_note": "இந்த நெட்வொர்க் உங்கள் வீட்டில் எச்சரிக்கையை எழுப்பியுள்ளது. இதில் இணைய வேண்டாம். \"ஆம்\" என்று சொன்னாலும் இது தெரிந்த நெட்வொர்க் எனக் குறிக்கப்படாது.",
        "you_answered": "உங்கள் பதில்: {answer}",
        "expires": "இந்த இணைப்பு {when} UTC வரை செயல்படும்.",
        "privacy": "இந்தப் பக்கம் உங்கள் தனிப்பட்ட விவரங்கள் எதையும் கேட்காது, உள்நுழைவும் தேவையில்லை.",
        "demo": "உருவகப்படுத்தப்பட்ட தரவுடன் கூடிய டெமோ. எந்தச் செய்தியும் அனுப்பப்படவில்லை.",
        "language": "மொழி",
        "error.expired": "இந்த இணைப்பின் காலம் முடிந்துவிட்டது. இன்னும் பதில் அளிக்க வேண்டுமானால், உங்கள் இணைய சேவை வழங்குநரிடம் புதிய இணைப்பைக் கேளுங்கள்.",
        "error.unknown": "இந்த இணைப்பு செல்லாது. இதற்குப் பதிலாகப் புதிய இணைப்பு அனுப்பப்பட்டிருக்கலாம்.",
        "error.gone": "இந்த நெட்வொர்க் இப்போது உங்கள் வழங்குநரின் பதிவுகளில் இல்லை. பதில் அளிக்க எதுவும் இல்லை.",
    },
}

LANG_NAMES = {"en": "English", "hi": "हिन्दी", "ta": "தமிழ்"}

# GSM 03.38 basic character set (the extension table is left out: those characters count double).
_GSM7 = set(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def clean_ssid(ssid: str) -> str:
    """The network name with control characters removed (it is quoted into an SMS and a page)."""
    return _CONTROL.sub(" ", ssid or "").strip() or "?"


def sms_measure(text: str) -> dict[str, Any]:
    """Encoding (GSM-7 or UCS-2), length in that encoding's units and the number of SMS segments."""
    if all(c in _GSM7 for c in text):
        chars = len(text)
        segments = 1 if chars <= 160 else -(-chars // 153)
        return {"encoding": "GSM-7", "chars": chars, "segments": segments}
    chars = len(text.encode("utf-16-le")) // 2
    segments = 1 if chars <= 70 else -(-chars // 67)
    return {"encoding": "UCS-2", "chars": chars, "segments": segments}


def compose_sms(lang: str, ssid: str, link: str) -> dict[str, Any]:
    """The household SMS in `lang`: `text`, `chars`, `encoding`, `segments` and the `limit` used.

    A network name that would push the message over the limit is shortened with "..."; the link is never cut.
    """
    limit = SMS_LIMITS[lang]
    name = clean_ssid(ssid)
    text = SMS[lang].format(ssid=name, link=link)
    m = sms_measure(text)
    while m["chars"] > limit and len(name) > 1:
        name = name[:-1]
        text = SMS[lang].format(ssid=name.rstrip() + "...", link=link)
        m = sms_measure(text)
    return {"lang": lang, "text": text, "limit": limit, **m}


def page_texts(lang: str, ssid: str) -> dict[str, Any]:
    """The page strings in `lang`, with the network name filled into the question."""
    t = dict(TEXTS[lang])
    t["question"] = t["question"].format(ssid=clean_ssid(ssid))
    t["safety"] = list(t["safety"])
    return t
