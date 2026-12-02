"""Localised message and IVR script templates (English, Hindi, Kannada)."""
from __future__ import annotations

COMPONENT_NAMES = {
    "en": {"RED_CELLS": "red cells", "PLATELETS": "platelets", "PLASMA": "plasma", "WHOLE_BLOOD": "whole blood"},
    "hi": {"RED_CELLS": "लाल रक्त कोशिकाएँ", "PLATELETS": "प्लेटलेट्स", "PLASMA": "प्लाज़्मा", "WHOLE_BLOOD": "संपूर्ण रक्त"},
    "kn": {"RED_CELLS": "ಕೆಂಪು ರಕ್ತ ಕಣಗಳು", "PLATELETS": "ಪ್ಲೇಟ್‌ಲೆಟ್‌ಗಳು", "PLASMA": "ಪ್ಲಾಸ್ಮಾ", "WHOLE_BLOOD": "ಸಂಪೂರ್ಣ ರಕ್ತ"},
}

SMS = {
    "REQUEST": {
        "en": "BloodBridge: {hospital} (verified) urgently needs {group} {component}. You are ~{eta} min away. Open the app or reply YES / NO. Final eligibility is checked by medical staff.",
        "hi": "ब्लडब्रिज: {hospital} (सत्यापित) को तुरंत {group} {component} की ज़रूरत है। आप लगभग {eta} मिनट दूर हैं। ऐप खोलें या YES / NO लिखें। अंतिम पात्रता चिकित्सा कर्मचारी तय करेंगे।",
        "kn": "ಬ್ಲಡ್‌ಬ್ರಿಡ್ಜ್: {hospital} (ಪರಿಶೀಲಿತ) ಗೆ ತುರ್ತಾಗಿ {group} {component} ಬೇಕಾಗಿದೆ. ನೀವು ಸುಮಾರು {eta} ನಿಮಿಷ ದೂರದಲ್ಲಿದ್ದೀರಿ. ಆ್ಯಪ್ ತೆರೆಯಿರಿ ಅಥವಾ YES / NO ಎಂದು ಉತ್ತರಿಸಿ. ಅಂತಿಮ ಅರ್ಹತೆಯನ್ನು ವೈದ್ಯಕೀಯ ಸಿಬ್ಬಂದಿ ನಿರ್ಧರಿಸುತ್ತಾರೆ.",
    },
    "STAND_DOWN": {
        "en": "BloodBridge: The request at {hospital} has been filled. Please stand down. Thank you for being ready to help.",
        "hi": "ब्लडब्रिज: {hospital} का अनुरोध पूरा हो गया है। कृपया अब न आएँ। मदद के लिए तैयार रहने के लिए धन्यवाद।",
        "kn": "ಬ್ಲಡ್‌ಬ್ರಿಡ್ಜ್: {hospital} ವಿನಂತಿ ಪೂರ್ಣಗೊಂಡಿದೆ. ದಯವಿಟ್ಟು ಬರುವ ಅಗತ್ಯವಿಲ್ಲ. ಸಹಾಯಕ್ಕೆ ಸಿದ್ಧರಾಗಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು.",
    },
    "PRE_ALERT": {
        "en": "BloodBridge: {group} {component} demand is expected to rise in the next two weeks. If you are able to donate, please keep your availability up to date.",
        "hi": "ब्लडब्रिज: अगले दो हफ़्तों में {group} {component} की माँग बढ़ने की संभावना है। अगर आप दान कर सकते हैं, तो कृपया अपनी उपलब्धता अपडेट रखें।",
        "kn": "ಬ್ಲಡ್‌ಬ್ರಿಡ್ಜ್: ಮುಂದಿನ ಎರಡು ವಾರಗಳಲ್ಲಿ {group} {component} ಬೇಡಿಕೆ ಹೆಚ್ಚಾಗುವ ನಿರೀಕ್ಷೆಯಿದೆ. ನೀವು ದಾನ ಮಾಡಲು ಸಾಧ್ಯವಾದರೆ, ದಯವಿಟ್ಟು ನಿಮ್ಮ ಲಭ್ಯತೆಯನ್ನು ನವೀಕರಿಸಿ.",
    },
}

VOICE = {
    "REQUEST": {
        "en": "Hello, this is BloodBridge calling on behalf of {hospital}, a verified hospital. A patient urgently needs {group} {component}. You are about {eta} minutes away. If you can go now, press 1. If not this time, press 2. Final eligibility will be checked by medical staff. Thank you.",
        "hi": "नमस्ते, यह ब्लडब्रिज की ओर से {hospital} के लिए कॉल है, जो एक सत्यापित अस्पताल है। एक मरीज़ को तुरंत {group} {component} की ज़रूरत है। आप लगभग {eta} मिनट की दूरी पर हैं। अगर आप अभी जा सकते हैं, तो 1 दबाएँ। अगर इस बार नहीं, तो 2 दबाएँ। अंतिम पात्रता की जाँच चिकित्सा कर्मचारी करेंगे। धन्यवाद।",
        "kn": "ನಮಸ್ಕಾರ, ಇದು ಪರಿಶೀಲಿತ ಆಸ್ಪತ್ರೆ {hospital} ಪರವಾಗಿ ಬ್ಲಡ್‌ಬ್ರಿಡ್ಜ್‌ನಿಂದ ಕರೆ. ಒಬ್ಬ ರೋಗಿಗೆ ತುರ್ತಾಗಿ {group} {component} ಅಗತ್ಯವಿದೆ. ನೀವು ಸುಮಾರು {eta} ನಿಮಿಷಗಳ ದೂರದಲ್ಲಿದ್ದೀರಿ. ಈಗ ಹೋಗಲು ಸಾಧ್ಯವಾದರೆ 1 ಒತ್ತಿ. ಈ ಬಾರಿ ಸಾಧ್ಯವಿಲ್ಲದಿದ್ದರೆ 2 ಒತ್ತಿ. ಅಂತಿಮ ಅರ್ಹತೆಯನ್ನು ವೈದ್ಯಕೀಯ ಸಿಬ್ಬಂದಿ ಪರಿಶೀಲಿಸುತ್ತಾರೆ. ಧನ್ಯವಾದಗಳು.",
    },
    "STAND_DOWN": {
        "en": "Hello, this is BloodBridge. The request at {hospital} has now been filled, so you do not need to travel. Thank you for being ready to help.",
        "hi": "नमस्ते, यह ब्लडब्रिज है। {hospital} का अनुरोध पूरा हो गया है, इसलिए आपको आने की ज़रूरत नहीं है। मदद के लिए तैयार रहने के लिए धन्यवाद।",
        "kn": "ನಮಸ್ಕಾರ, ಇದು ಬ್ಲಡ್‌ಬ್ರಿಡ್ಜ್. {hospital} ವಿನಂತಿ ಈಗ ಪೂರ್ಣಗೊಂಡಿದೆ, ಆದ್ದರಿಂದ ನೀವು ಪ್ರಯಾಣಿಸುವ ಅಗತ್ಯವಿಲ್ಲ. ಸಹಾಯಕ್ಕೆ ಸಿದ್ಧರಾಗಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು.",
    },
}


def _fill(template: str, lang: str, ctx: dict) -> str:
    comp = COMPONENT_NAMES.get(lang, COMPONENT_NAMES["en"]).get(ctx.get("component", ""), ctx.get("component", ""))
    return template.format(
        hospital=ctx.get("hospital", ""), group=ctx.get("group", ""), component=comp, eta=ctx.get("eta", "?"),
    )


def sms_text(kind: str, lang: str, ctx: dict) -> str:
    table = SMS.get(kind, SMS["REQUEST"])
    return _fill(table.get(lang, table["en"]), lang, ctx)


def voice_script(kind: str, lang: str, ctx: dict) -> str:
    table = VOICE.get(kind)
    if table is None:
        return sms_text(kind, lang, ctx)
    return _fill(table.get(lang, table["en"]), lang, ctx)
