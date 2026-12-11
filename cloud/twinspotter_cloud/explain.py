"""Plain-language explanations in English, Hindi and Tamil.

Each explanation is assembled from fixed templates. Every value placed into a
template is read from the event itself, so an explanation cannot state anything
the event does not contain. Free-text fields that the edge sends (evidence
`observed` / `expected`, and plan `detail` for unknown actions) are quoted as received.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .queries import incident_kind

LANGS = ("en", "hi", "ta")

TEMPLATES: dict[str, dict[str, str]] = {
    "en": {
        "twin.title": "Evil twin detected",
        "twin.happened": 'A transmitter copied your Wi-Fi network "{ssid}".',
        "twin.cloned": "It used the same hardware address as your access point ({bssid}).",
        "twin.not_cloned": "It used a different hardware address ({bssid}).",
        "twin.risk": "A device that joins the copy can have its traffic watched.",
        "twin.open": "The copy asks for no password.",
        "twin.security": "The copy offers {security} security.",
        "downgrade.title": "Security downgrade attempt",
        "downgrade.happened": 'A transmitter offered your network "{ssid}" with weaker security ({security}).',
        "downgrade.client": "Device {client} connected with the weaker security.",
        "downgrade.risk": "Devices that connect to it lose WPA3 protection. An attacker can then try to guess the Wi-Fi password.",
        "downgrade.todo": "Switch the main network to WPA3-only when all devices support it.",
        "downgrade.todo_client": "On device {client}, forget the network and join it again.",
        "notice.title": "Same-name network to confirm",
        "notice.happened": "Another network with your network's name \"{ssid}\" appeared nearby.",
        "notice.address": "Its hardware address ({bssid}) is not one of your access points.",
        "notice.meaning": "It may be a neighbour's network with the same name, or a copy set up to lure your devices. No sign of harm to your devices has been seen so far.",
        "notice.open": "It asks for no password.",
        "notice.security": "It offers {security} security.",
        "notice.todo": "Ask the household whether it is a neighbour's network. If it is, the operator can mark it as known. Do not join it until then.",
        "notice.urgency": "Check soon: confirm whether you know this network.",
        "incident.witnesses": "Witnesses that heard it: {heard} of {total} ({names}).",
        "incident.fp": "Radio fingerprint: {fp}.",
        "incident.ttd": "Time to detect: {seconds} s.",
        "incident.score": "Confidence: {pct}%.",
        "todo.critical": "Do not join this network until the operator confirms it is safe. The operator should look for the transmitter near this home.",
        "todo.warning": "Watch for more alerts. Check that devices join only the home network.",
        "todo.info": "No action needed now.",
        "urgency.critical": "Urgent: act now.",
        "urgency.warning": "Check soon.",
        "urgency.info": "Not urgent.",
        "evidence.line": "{witness}: {check}. Observed: {observed}. Expected: {expected}.",
        "readiness.title": "WPA3 readiness report",
        "readiness.score": "WPA3 readiness score: {score} out of 100.",
        "readiness.mode": "Current security mode: {mode}.",
        "readiness.ready": "Devices ready for WPA3: {ready} of {total}.",
        "readiness.transition": "Devices that need transition mode: {count}.",
        "readiness.legacy": "Legacy devices: {count}.",
        "readiness.blocked": "Some devices cannot use WPA3-only. They block the switch.",
        "readiness.clear": "All devices can use WPA3. The network can switch to WPA3-only.",
        "readiness.todo": "Follow the migration plan below.",
        "readiness.todo_none": "No change needed.",
        "readiness.urgency": "Not urgent. Plan the change.",
        "plan.move_to_iot_network": "Move legacy devices to a separate IoT network. Devices to move: {count}.",
        "plan.require_pmf": "Require protected management frames (PMF) on the main network.",
        "plan.set_wpa3_only": "Switch the main network to WPA3-only.",
        "plan.enable_transition_disable": "Turn on WPA3 Transition Disable, so devices refuse a WPA2 copy of this network. Do this only after every device supports WPA3.",
        "heartbeat.title": "Gateway status",
        "heartbeat.online": "Witnesses online: {online}.",
        "heartbeat.frames": "Frames processed: {frames}.",
        "heartbeat.load": "CPU: {cpu}%. Memory: {mem} MB.",
        "heartbeat.meaning": "TwinSpotter is running in this home.",
        "heartbeat.todo": "No action needed.",
        "heartbeat.urgency": "Not urgent.",
    },
    "hi": {
        "twin.title": "नकली वाई-फ़ाई नेटवर्क मिला",
        "twin.happened": 'एक ट्रांसमीटर ने आपके वाई-फ़ाई नेटवर्क "{ssid}" की नकल की।',
        "twin.cloned": "उसने आपके एक्सेस पॉइंट का हार्डवेयर पता ({bssid}) इस्तेमाल किया।",
        "twin.not_cloned": "उसने एक अलग हार्डवेयर पता ({bssid}) इस्तेमाल किया।",
        "twin.risk": "नकली नेटवर्क से जुड़ने वाले उपकरण का डेटा देखा जा सकता है।",
        "twin.open": "नकली नेटवर्क पासवर्ड नहीं माँगता।",
        "twin.security": "नकली नेटवर्क {security} सुरक्षा दिखाता है।",
        "downgrade.title": "सुरक्षा घटाने की कोशिश",
        "downgrade.happened": 'एक ट्रांसमीटर ने आपका नेटवर्क "{ssid}" कमज़ोर सुरक्षा ({security}) के साथ दिखाया।',
        "downgrade.client": "उपकरण {client} कमज़ोर सुरक्षा के साथ जुड़ा।",
        "downgrade.risk": "इससे जुड़ने वाले उपकरणों को WPA3 सुरक्षा नहीं मिलती। हमलावर फिर वाई-फ़ाई पासवर्ड का अनुमान लगाने की कोशिश कर सकता है।",
        "downgrade.todo": "सभी उपकरण तैयार होने पर मुख्य नेटवर्क को सिर्फ़ WPA3 पर करें।",
        "downgrade.todo_client": "उपकरण {client} पर नेटवर्क को भूलें और फिर से जोड़ें।",
        "notice.title": "एक ही नाम का नया नेटवर्क: पुष्टि करें",
        "notice.happened": 'आपके नेटवर्क के नाम "{ssid}" वाला एक और नेटवर्क पास में दिखा।',
        "notice.address": "उसका हार्डवेयर पता ({bssid}) आपके किसी एक्सेस पॉइंट का नहीं है।",
        "notice.meaning": "यह उसी नाम वाला किसी पड़ोसी का नेटवर्क हो सकता है, या आपके उपकरणों को फँसाने के लिए बनाई गई नकल। अब तक आपके उपकरणों को नुकसान का कोई संकेत नहीं मिला है।",
        "notice.open": "यह नेटवर्क पासवर्ड नहीं माँगता।",
        "notice.security": "यह नेटवर्क {security} सुरक्षा दिखाता है।",
        "notice.todo": "घर के लोगों से पूछें कि क्या यह किसी पड़ोसी का नेटवर्क है। अगर है, तो ऑपरेटर इसे जाना-पहचाना नेटवर्क चिह्नित कर सकता है। तब तक इससे न जुड़ें।",
        "notice.urgency": "जल्द जाँच करें: पुष्टि करें कि क्या आप इस नेटवर्क को जानते हैं।",
        "incident.witnesses": "इसे सुनने वाले विटनेस: {total} में से {heard} ({names})।",
        "incident.fp": "रेडियो फ़िंगरप्रिंट: {fp}।",
        "incident.ttd": "पहचान का समय: {seconds} सेकंड।",
        "incident.score": "भरोसा: {pct}%।",
        "todo.critical": "ऑपरेटर की पुष्टि तक इस नेटवर्क से न जुड़ें। ऑपरेटर इस घर के पास ट्रांसमीटर को खोजे।",
        "todo.warning": "आगे के अलर्ट पर नज़र रखें। जाँचें कि उपकरण सिर्फ़ घर के नेटवर्क से जुड़ें।",
        "todo.info": "अभी कुछ करने की ज़रूरत नहीं है।",
        "urgency.critical": "बहुत ज़रूरी: अभी कार्रवाई करें।",
        "urgency.warning": "जल्द जाँच करें।",
        "urgency.info": "ज़रूरी नहीं।",
        "evidence.line": "{witness}: {check}। देखा गया: {observed}। अपेक्षित: {expected}।",
        "readiness.title": "WPA3 तैयारी रिपोर्ट",
        "readiness.score": "WPA3 तैयारी स्कोर: 100 में से {score}।",
        "readiness.mode": "मौजूदा सुरक्षा मोड: {mode}।",
        "readiness.ready": "WPA3 के लिए तैयार उपकरण: {total} में से {ready}।",
        "readiness.transition": "जिन उपकरणों को ट्रांज़िशन मोड चाहिए: {count}।",
        "readiness.legacy": "पुराने उपकरण: {count}।",
        "readiness.blocked": "कुछ उपकरण सिर्फ़ WPA3 पर नहीं चल सकते। वे बदलाव को रोकते हैं।",
        "readiness.clear": "सभी उपकरण WPA3 चला सकते हैं। नेटवर्क सिर्फ़ WPA3 पर जा सकता है।",
        "readiness.todo": "नीचे दी गई योजना का पालन करें।",
        "readiness.todo_none": "कोई बदलाव ज़रूरी नहीं।",
        "readiness.urgency": "ज़रूरी नहीं। बदलाव की योजना बनाएँ।",
        "plan.move_to_iot_network": "पुराने उपकरणों को अलग IoT नेटवर्क पर ले जाएँ। ले जाने वाले उपकरण: {count}।",
        "plan.require_pmf": "मुख्य नेटवर्क पर प्रोटेक्टेड मैनेजमेंट फ़्रेम (PMF) ज़रूरी करें।",
        "plan.set_wpa3_only": "मुख्य नेटवर्क को सिर्फ़ WPA3 पर करें।",
        "plan.enable_transition_disable": "WPA3 ट्रांज़िशन डिसेबल चालू करें, ताकि उपकरण इस नेटवर्क की WPA2 नकल से न जुड़ें। यह तभी करें जब सभी उपकरण WPA3 चला सकें।",
        "heartbeat.title": "गेटवे की स्थिति",
        "heartbeat.online": "ऑनलाइन विटनेस: {online}।",
        "heartbeat.frames": "जाँचे गए फ़्रेम: {frames}।",
        "heartbeat.load": "CPU: {cpu}%। मेमोरी: {mem} MB।",
        "heartbeat.meaning": "इस घर में TwinSpotter चल रहा है।",
        "heartbeat.todo": "कुछ करने की ज़रूरत नहीं है।",
        "heartbeat.urgency": "ज़रूरी नहीं।",
    },
    "ta": {
        "twin.title": "போலி வைஃபை நெட்வொர்க் கண்டறியப்பட்டது",
        "twin.happened": 'ஒரு டிரான்ஸ்மிட்டர் உங்கள் வைஃபை நெட்வொர்க் "{ssid}"-ஐ நகலெடுத்தது.',
        "twin.cloned": "அது உங்கள் அக்சஸ் பாயிண்டின் அதே வன்பொருள் முகவரியை ({bssid}) பயன்படுத்தியது.",
        "twin.not_cloned": "அது வேறு வன்பொருள் முகவரியை ({bssid}) பயன்படுத்தியது.",
        "twin.risk": "போலி நெட்வொர்க்கில் இணையும் சாதனத்தின் தரவை மற்றவர் பார்க்க முடியும்.",
        "twin.open": "போலி நெட்வொர்க் கடவுச்சொல் கேட்பதில்லை.",
        "twin.security": "போலி நெட்வொர்க் {security} பாதுகாப்பைக் காட்டுகிறது.",
        "downgrade.title": "பாதுகாப்பைக் குறைக்கும் முயற்சி",
        "downgrade.happened": 'ஒரு டிரான்ஸ்மிட்டர் உங்கள் நெட்வொர்க் "{ssid}"-ஐ பலவீனமான பாதுகாப்புடன் ({security}) காட்டியது.',
        "downgrade.client": "சாதனம் {client} பலவீனமான பாதுகாப்புடன் இணைந்தது.",
        "downgrade.risk": "இதில் இணையும் சாதனங்களுக்கு WPA3 பாதுகாப்பு கிடைக்காது. பிறகு தாக்குபவர் வைஃபை கடவுச்சொல்லை ஊகிக்க முயலலாம்.",
        "downgrade.todo": "எல்லா சாதனங்களும் தயாரானதும் முதன்மை நெட்வொர்க்கை WPA3 மட்டும் என மாற்றுங்கள்.",
        "downgrade.todo_client": "சாதனம் {client}-இல் நெட்வொர்க்கை நீக்கி மீண்டும் இணையுங்கள்.",
        "notice.title": "அதே பெயரில் புதிய நெட்வொர்க்: உறுதிசெய்யவும்",
        "notice.happened": 'உங்கள் நெட்வொர்க்கின் பெயர் "{ssid}" கொண்ட இன்னொரு நெட்வொர்க் அருகில் தோன்றியது.',
        "notice.address": "அதன் வன்பொருள் முகவரி ({bssid}) உங்கள் அக்சஸ் பாயிண்ட்கள் எதனுடையதும் அல்ல.",
        "notice.meaning": "இது அதே பெயருள்ள அண்டை வீட்டாரின் நெட்வொர்க்காக இருக்கலாம், அல்லது உங்கள் சாதனங்களை ஈர்க்க அமைக்கப்பட்ட நகலாக இருக்கலாம். இதுவரை உங்கள் சாதனங்களுக்குப் பாதிப்பு எதுவும் காணப்படவில்லை.",
        "notice.open": "இந்த நெட்வொர்க் கடவுச்சொல் கேட்பதில்லை.",
        "notice.security": "இந்த நெட்வொர்க் {security} பாதுகாப்பைக் காட்டுகிறது.",
        "notice.todo": "இது அண்டை வீட்டாரின் நெட்வொர்க்கா என்று வீட்டில் உள்ளவர்களிடம் கேளுங்கள். ஆம் என்றால், ஆபரேட்டர் அதைத் தெரிந்த நெட்வொர்க் எனக் குறிக்கலாம். அதுவரை அதில் இணைய வேண்டாம்.",
        "notice.urgency": "விரைவில் சரிபாருங்கள்: இந்த நெட்வொர்க் உங்களுக்குத் தெரிந்ததா என்று உறுதிசெய்யுங்கள்.",
        "incident.witnesses": "இதைக் கேட்ட விட்னஸ்கள்: {total}-இல் {heard} ({names}).",
        "incident.fp": "ரேடியோ கைரேகை: {fp}.",
        "incident.ttd": "கண்டறிய ஆன நேரம்: {seconds} விநாடி.",
        "incident.score": "நம்பகத்தன்மை: {pct}%.",
        "todo.critical": "ஆபரேட்டர் உறுதி செய்யும் வரை இந்த நெட்வொர்க்கில் இணைய வேண்டாம். ஆபரேட்டர் இந்த வீட்டின் அருகே டிரான்ஸ்மிட்டரைத் தேட வேண்டும்.",
        "todo.warning": "மேலும் எச்சரிக்கைகளைக் கவனியுங்கள். சாதனங்கள் வீட்டு நெட்வொர்க்கில் மட்டும் இணைவதைச் சரிபாருங்கள்.",
        "todo.info": "இப்போது நடவடிக்கை தேவையில்லை.",
        "urgency.critical": "அவசரம்: உடனே நடவடிக்கை எடுங்கள்.",
        "urgency.warning": "விரைவில் சரிபாருங்கள்.",
        "urgency.info": "அவசரம் இல்லை.",
        "evidence.line": "{witness}: {check}. கண்டது: {observed}. எதிர்பார்த்தது: {expected}.",
        "readiness.title": "WPA3 தயார்நிலை அறிக்கை",
        "readiness.score": "WPA3 தயார்நிலை மதிப்பெண்: 100-க்கு {score}.",
        "readiness.mode": "தற்போதைய பாதுகாப்பு முறை: {mode}.",
        "readiness.ready": "WPA3-க்குத் தயாரான சாதனங்கள்: {total}-இல் {ready}.",
        "readiness.transition": "டிரான்சிஷன் முறை தேவைப்படும் சாதனங்கள்: {count}.",
        "readiness.legacy": "பழைய சாதனங்கள்: {count}.",
        "readiness.blocked": "சில சாதனங்கள் WPA3 மட்டும் உள்ள நெட்வொர்க்கில் இயங்காது. அவை மாற்றத்தைத் தடுக்கின்றன.",
        "readiness.clear": "எல்லா சாதனங்களும் WPA3 பயன்படுத்த முடியும். நெட்வொர்க்கை WPA3 மட்டும் என மாற்றலாம்.",
        "readiness.todo": "கீழே உள்ள திட்டத்தைப் பின்பற்றுங்கள்.",
        "readiness.todo_none": "மாற்றம் தேவையில்லை.",
        "readiness.urgency": "அவசரம் இல்லை. மாற்றத்தைத் திட்டமிடுங்கள்.",
        "plan.move_to_iot_network": "பழைய சாதனங்களை தனி IoT நெட்வொர்க்குக்கு மாற்றுங்கள். மாற்ற வேண்டிய சாதனங்கள்: {count}.",
        "plan.require_pmf": "முதன்மை நெட்வொர்க்கில் பாதுகாக்கப்பட்ட மேலாண்மை ஃப்ரேம்களை (PMF) கட்டாயமாக்குங்கள்.",
        "plan.set_wpa3_only": "முதன்மை நெட்வொர்க்கை WPA3 மட்டும் என மாற்றுங்கள்.",
        "plan.enable_transition_disable": "WPA3 டிரான்சிஷன் டிசேபிள் வசதியை இயக்குங்கள்; அப்போது சாதனங்கள் இந்த நெட்வொர்க்கின் WPA2 நகலை ஏற்காது. எல்லா சாதனங்களும் WPA3 ஆதரித்த பிறகே இதைச் செய்யுங்கள்.",
        "heartbeat.title": "கேட்வே நிலை",
        "heartbeat.online": "இயங்கும் விட்னஸ்கள்: {online}.",
        "heartbeat.frames": "சரிபார்த்த ஃப்ரேம்கள்: {frames}.",
        "heartbeat.load": "CPU: {cpu}%. நினைவகம்: {mem} MB.",
        "heartbeat.meaning": "இந்த வீட்டில் TwinSpotter இயங்குகிறது.",
        "heartbeat.todo": "நடவடிக்கை தேவையில்லை.",
        "heartbeat.urgency": "அவசரம் இல்லை.",
    },
}

CHECK_NAMES: dict[str, dict[str, str]] = {
    "en": {
        "self_bssid": "Own address sent by another transmitter",
        "seq_interleave": "Two sequence counters",
        "skew_bimodal": "Two clock drift rates",
        "ie_mismatch": "Beacon contents changed",
        "rssi_geometry": "Signal strength does not fit the location",
        "ssid_impersonation": "Home network name from an unknown transmitter",
        "rsn_downgrade": "Weaker security advertised",
        "client_downgrade": "Device moved to weaker security",
        "new_same_ssid_bssid": "New network with the home name",
        "spoofed_deauth": "Fake disconnect messages",
        "client_capture": "Your device joined the other network",
        "element_copy": "Copied beacon contents",
        "stronger_than_neighbours": "Stronger than nearby networks",
    },
    "hi": {
        "self_bssid": "अपना पता किसी दूसरे ट्रांसमीटर से",
        "seq_interleave": "दो सीक्वेंस काउंटर",
        "skew_bimodal": "घड़ी की दो अलग दरें",
        "ie_mismatch": "बीकन की सामग्री बदली",
        "rssi_geometry": "सिग्नल की ताकत जगह से मेल नहीं खाती",
        "ssid_impersonation": "अनजान ट्रांसमीटर से घर के नेटवर्क का नाम",
        "rsn_downgrade": "कमज़ोर सुरक्षा दिखाई गई",
        "client_downgrade": "उपकरण कमज़ोर सुरक्षा पर गया",
        "new_same_ssid_bssid": "घर के नाम वाला नया नेटवर्क",
        "spoofed_deauth": "नकली डिस्कनेक्ट संदेश",
        "client_capture": "आपका उपकरण दूसरे नेटवर्क से जुड़ा",
        "element_copy": "बीकन की सामग्री की नकल",
        "stronger_than_neighbours": "आसपास के नेटवर्कों से तेज़ सिग्नल",
    },
    "ta": {
        "self_bssid": "சொந்த முகவரி வேறு டிரான்ஸ்மிட்டரில் இருந்து",
        "seq_interleave": "இரண்டு வரிசை எண் கவுண்டர்கள்",
        "skew_bimodal": "இரண்டு வேறுபட்ட கடிகார வேகங்கள்",
        "ie_mismatch": "பீக்கன் உள்ளடக்கம் மாறியது",
        "rssi_geometry": "சிக்னல் வலிமை இடத்துடன் பொருந்தவில்லை",
        "ssid_impersonation": "அறியாத டிரான்ஸ்மிட்டரில் இருந்து வீட்டு நெட்வொர்க் பெயர்",
        "rsn_downgrade": "பலவீனமான பாதுகாப்பு அறிவிக்கப்பட்டது",
        "client_downgrade": "சாதனம் பலவீனமான பாதுகாப்புக்கு மாறியது",
        "new_same_ssid_bssid": "வீட்டு நெட்வொர்க் பெயருடன் புதிய நெட்வொர்க்",
        "spoofed_deauth": "போலி துண்டிப்புச் செய்திகள்",
        "client_capture": "உங்கள் சாதனம் மற்ற நெட்வொர்க்கில் இணைந்தது",
        "element_copy": "நகலெடுக்கப்பட்ட பீக்கன் உள்ளடக்கம்",
        "stronger_than_neighbours": "அருகிலுள்ள நெட்வொர்க்குகளை விட வலுவான சிக்னல்",
    },
}

# One plain-language note per check introduced with notices and alarms (design section 14).
# Shown once per explanation as `check_notes`; older checks have no note.
CHECK_DESCRIPTIONS: dict[str, dict[str, str]] = {
    "en": {
        "new_same_ssid_bssid": "a network that was not here before uses your home network's name. A neighbour's network can do this too, so it needs a check.",
        "spoofed_deauth": "messages that disconnect devices were sent in your access point's name, but your access point did not send them. This is how an attacker pushes devices off the real network.",
        "client_capture": "a device that belongs to this home connected to the other network instead of yours.",
        "element_copy": "the other network's beacons are a near-exact copy of your access point's. A neighbour's own equipment rarely does this.",
        "stronger_than_neighbours": "the other network's signal is stronger than other nearby networks. On its own this proves nothing; it adds weight to other signs.",
    },
    "hi": {
        "new_same_ssid_bssid": "एक ऐसा नेटवर्क, जो पहले यहाँ नहीं था, आपके घर के नेटवर्क का नाम इस्तेमाल कर रहा है। किसी पड़ोसी का नेटवर्क भी ऐसा कर सकता है, इसलिए इसकी जाँच ज़रूरी है।",
        "spoofed_deauth": "उपकरणों को डिस्कनेक्ट करने वाले संदेश आपके एक्सेस पॉइंट के नाम से भेजे गए, पर आपके एक्सेस पॉइंट ने उन्हें नहीं भेजा। हमलावर इसी तरह उपकरणों को असली नेटवर्क से हटाता है।",
        "client_capture": "इस घर का एक उपकरण आपके नेटवर्क के बजाय दूसरे नेटवर्क से जुड़ गया।",
        "element_copy": "दूसरे नेटवर्क के बीकन लगभग हूबहू आपके एक्सेस पॉइंट के बीकन जैसे हैं। किसी पड़ोसी के अपने उपकरण से ऐसा कम ही होता है।",
        "stronger_than_neighbours": "दूसरे नेटवर्क का सिग्नल आसपास के बाकी नेटवर्कों से तेज़ है। सिर्फ़ इससे कुछ साबित नहीं होता; यह दूसरे संकेतों को वज़न देता है।",
    },
    "ta": {
        "new_same_ssid_bssid": "முன்பு இங்கு இல்லாத ஒரு நெட்வொர்க் உங்கள் வீட்டு நெட்வொர்க்கின் பெயரைப் பயன்படுத்துகிறது. அண்டை வீட்டாரின் நெட்வொர்க்கும் இப்படி இருக்கலாம், எனவே சரிபார்க்க வேண்டும்.",
        "spoofed_deauth": "சாதனங்களைத் துண்டிக்கும் செய்திகள் உங்கள் அக்சஸ் பாயிண்டின் பெயரில் அனுப்பப்பட்டன, ஆனால் உங்கள் அக்சஸ் பாயிண்ட் அவற்றை அனுப்பவில்லை. தாக்குபவர் இப்படித்தான் சாதனங்களை உண்மையான நெட்வொர்க்கிலிருந்து வெளியேற்றுவார்.",
        "client_capture": "இந்த வீட்டைச் சேர்ந்த ஒரு சாதனம் உங்கள் நெட்வொர்க்குக்குப் பதிலாக மற்ற நெட்வொர்க்கில் இணைந்தது.",
        "element_copy": "மற்ற நெட்வொர்க்கின் பீக்கன்கள் உங்கள் அக்சஸ் பாயிண்டின் பீக்கன்களின் ஏறக்குறைய அப்படியே உள்ள நகல். அண்டை வீட்டாரின் சொந்தக் கருவியில் இது அரிதாகவே நடக்கும்.",
        "stronger_than_neighbours": "மற்ற நெட்வொர்க்கின் சிக்னல் அருகிலுள்ள பிற நெட்வொர்க்குகளை விட வலுவாக உள்ளது. இது மட்டும் எதையும் நிரூபிக்காது; மற்ற அறிகுறிகளுக்கு வலு சேர்க்கிறது.",
    },
}

# Short labels for migration-plan actions.
ACTION_NAMES: dict[str, dict[str, str]] = {
    "en": {
        "move_to_iot_network": "Move to IoT network",
        "require_pmf": "Require PMF",
        "set_wpa3_only": "Set WPA3-only",
        "enable_transition_disable": "Turn on Transition Disable",
    },
    "hi": {
        "move_to_iot_network": "IoT नेटवर्क पर ले जाएँ",
        "require_pmf": "PMF ज़रूरी करें",
        "set_wpa3_only": "सिर्फ़ WPA3 करें",
        "enable_transition_disable": "ट्रांज़िशन डिसेबल चालू करें",
    },
    "ta": {
        "move_to_iot_network": "IoT நெட்வொர்க்குக்கு மாற்றவும்",
        "require_pmf": "PMF-ஐ கட்டாயமாக்கவும்",
        "set_wpa3_only": "WPA3 மட்டும் என அமைக்கவும்",
        "enable_transition_disable": "டிரான்சிஷன் டிசேபிளை இயக்கவும்",
    },
}

FIELDS_USED = {
    "twin_detected": [
        "ssid", "subject_bssid", "bssid_cloned", "witnesses_heard", "witnesses_total", "attacker_fp",
        "time_to_detect_ms", "score", "advertised_security", "severity", "evidence",
    ],
    "downgrade_attempt": [
        "ssid", "advertised_security", "client_id", "witnesses_heard", "witnesses_total", "attacker_fp",
        "time_to_detect_ms", "score", "severity", "evidence",
    ],
    "readiness_report": ["home_score", "security_mode", "devices", "plan"],
    "heartbeat": ["witnesses_online", "frames_processed", "cpu_pct", "mem_mb"],
}


def _num(x: float) -> str:
    return f"{x:g}"


def _seconds(ms: int) -> str:
    return str((Decimal(ms) / 1000).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _strip(s: str) -> str:
    return s.strip().rstrip(".।")


class _T:
    def __init__(self, lang: str):
        if lang not in LANGS:
            raise ValueError(f"lang must be one of {', '.join(LANGS)}")
        self.lang = lang
        self.t = TEMPLATES[lang]

    def __call__(self, key: str, **kw: Any) -> str:
        return self.t[key].format(**kw)

    def has(self, key: str) -> bool:
        return key in self.t

    def check(self, name: str) -> str:
        return CHECK_NAMES[self.lang].get(name, name)

    def check_notes(self, evidence: list[dict[str, Any]]) -> list[str]:
        """One note per distinct check that has a description, in evidence order."""
        notes, seen = [], set()
        for e in evidence:
            c = e["check"]
            if c in seen or c not in CHECK_DESCRIPTIONS[self.lang]:
                continue
            seen.add(c)
            notes.append(f"{self.check(c)}: {CHECK_DESCRIPTIONS[self.lang][c]}")
        return notes


def _join(parts: list[str]) -> str:
    return " ".join(p for p in parts if p)


def _incident(ev: dict[str, Any], T: _T) -> dict[str, Any]:
    is_twin = ev["type"] == "twin_detected"
    sev = ev["severity"]
    heard = ev["witnesses_heard"]
    common = [
        T("incident.witnesses", heard=len(heard), total=ev["witnesses_total"], names=", ".join(heard) or "-"),
        T("incident.fp", fp=ev["attacker_fp"]),
        T("incident.ttd", seconds=_seconds(ev["time_to_detect_ms"])),
    ]
    score = T("incident.score", pct=int(round(ev["score"] * 100)))
    security = ev["advertised_security"]
    if incident_kind(ev) == "notice":
        # A new same-name network with no sign of harm: a question to confirm, not an attack.
        # The score is left out on purpose: it is not a confidence that this is an attack.
        title = T("notice.title")
        happened = [T("notice.happened", ssid=ev["ssid"]), T("notice.address", bssid=ev["subject_bssid"]), *common]
        meaning = [
            T("notice.meaning"),
            T("notice.open") if security.upper() == "OPEN" else T("notice.security", security=security),
        ]
        todo = [T("notice.todo")]
        urgency = T("notice.urgency")
    elif is_twin:
        title = T("twin.title")
        happened = [
            T("twin.happened", ssid=ev["ssid"]),
            T("twin.cloned" if ev["bssid_cloned"] else "twin.not_cloned", bssid=ev["subject_bssid"]),
            *common,
        ]
        meaning = [
            score,
            T("twin.risk"),
            T("twin.open") if security.upper() == "OPEN" else T("twin.security", security=security),
        ]
        todo = [T(f"todo.{sev}")]
        urgency = T(f"urgency.{sev}")
    else:
        title = T("downgrade.title")
        client = ev["client_id"]
        happened = [
            T("downgrade.happened", ssid=ev["ssid"], security=ev["advertised_security"]),
            T("downgrade.client", client=client) if client else "",
            *common,
        ]
        meaning = [score, T("downgrade.risk")]
        todo = [T(f"todo.{sev}"), T("downgrade.todo"), T("downgrade.todo_client", client=client) if client else ""]
        urgency = T(f"urgency.{sev}")
    evidence = [
        T(
            "evidence.line",
            witness=e["witness_id"],
            check=T.check(e["check"]),
            observed=_strip(e["observed"]),
            expected=_strip(e["expected"]),
        )
        for e in ev["evidence"]
    ]
    return {
        "title": title,
        "what_happened": _join(happened),
        "what_it_means": _join(meaning),
        "what_to_do": _join(todo),
        "urgency": urgency,
        "evidence": evidence,
        "check_notes": T.check_notes(ev["evidence"]),
        "steps": [],
    }


def _readiness(ev: dict[str, Any], T: _T) -> dict[str, Any]:
    devices = ev["devices"]
    counts = {v: sum(1 for d in devices if d["verdict"] == v) for v in ("wpa3_ready", "needs_transition", "legacy")}
    blocked = counts["needs_transition"] + counts["legacy"] > 0
    steps = []
    for p in sorted(ev["plan"], key=lambda s: s["step"]):
        key = f"plan.{p['action']}"
        text = T(key, count=counts["legacy"]) if T.has(key) else p["detail"]
        steps.append(f"{p['step']}. {text}")
    return {
        "title": T("readiness.title"),
        "what_happened": _join(
            [
                T("readiness.score", score=ev["home_score"]),
                T("readiness.mode", mode=ev["security_mode"]),
                T("readiness.ready", ready=counts["wpa3_ready"], total=len(devices)),
                T("readiness.transition", count=counts["needs_transition"]),
                T("readiness.legacy", count=counts["legacy"]),
            ]
        ),
        "what_it_means": T("readiness.blocked") if blocked else T("readiness.clear"),
        "what_to_do": T("readiness.todo") if steps else T("readiness.todo_none"),
        "urgency": T("readiness.urgency"),
        "evidence": [],
        "check_notes": [],
        "steps": steps,
    }


def _heartbeat(ev: dict[str, Any], T: _T) -> dict[str, Any]:
    return {
        "title": T("heartbeat.title"),
        "what_happened": _join(
            [
                T("heartbeat.online", online=ev["witnesses_online"]),
                T("heartbeat.frames", frames=ev["frames_processed"]),
                T("heartbeat.load", cpu=_num(ev["cpu_pct"]), mem=_num(ev["mem_mb"])),
            ]
        ),
        "what_it_means": T("heartbeat.meaning"),
        "what_to_do": T("heartbeat.todo"),
        "urgency": T("heartbeat.urgency"),
        "evidence": [],
        "check_notes": [],
        "steps": [],
    }


def explain_event(ev: dict[str, Any], lang: str = "en") -> dict[str, Any]:
    """Explain one validated contract event in the given language."""
    T = _T(lang)
    builder = {
        "twin_detected": _incident,
        "downgrade_attempt": _incident,
        "readiness_report": _readiness,
        "heartbeat": _heartbeat,
    }[ev["type"]]
    body = builder(ev, T)
    kind = incident_kind(ev) if ev["type"] in ("twin_detected", "downgrade_attempt") else None
    fields = FIELDS_USED[ev["type"]]
    if kind == "notice":
        fields = [f for f in fields if f != "score"]  # the notice template does not state the score
    return {
        "event_id": ev["event_id"],
        "event_type": ev["type"],
        "home_id": ev["home_id"],
        "ts": ev["ts"],
        "severity": ev["severity"],
        # alarm, warning, notice or info for twin and downgrade events; None for other types.
        "kind": kind,
        "lang": lang,
        **body,
        "fields_used": fields,
    }


def template_version() -> str:
    """Short hash of the English templates. Machine translations are made from the English output,
    so a change to any English template or check name gives a new version and invalidates them."""
    import hashlib
    import json

    blob = json.dumps(
        {"t": TEMPLATES["en"], "c": CHECK_NAMES["en"], "d": CHECK_DESCRIPTIONS["en"]}, sort_keys=True, ensure_ascii=False
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


TEMPLATE_VERSION = template_version()
