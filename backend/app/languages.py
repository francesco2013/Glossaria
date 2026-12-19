"""Language catalog, register options, and lightweight language detection."""

from __future__ import annotations

import re
from dataclasses import dataclass

try:  # langdetect is pure Python and ships its own profiles.
    from langdetect import DetectorFactory, LangDetectException, detect_langs

    DetectorFactory.seed = 0
except Exception:  # pragma: no cover - optional at import time for very small installs
    detect_langs = None  # type: ignore[assignment]
    LangDetectException = Exception  # type: ignore[assignment,misc]


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    native: str


# A deliberately broad catalog: every entry can be used as a target language.
LANGUAGES: list[Language] = [
    Language("af", "Afrikaans", "Afrikaans"),
    Language("sq", "Albanian", "Shqip"),
    Language("am", "Amharic", "አማርኛ"),
    Language("ar", "Arabic", "العربية"),
    Language("hy", "Armenian", "Հայերեն"),
    Language("as", "Assamese", "অসমীয়া"),
    Language("az", "Azerbaijani", "Azərbaycan dili"),
    Language("eu", "Basque", "Euskara"),
    Language("be", "Belarusian", "Беларуская"),
    Language("bn", "Bengali", "বাংলা"),
    Language("bs", "Bosnian", "Bosanski"),
    Language("bg", "Bulgarian", "Български"),
    Language("my", "Burmese", "မြန်မာဘာသာ"),
    Language("ca", "Catalan", "Català"),
    Language("zh-CN", "Chinese (Simplified)", "简体中文"),
    Language("zh-TW", "Chinese (Traditional)", "繁體中文"),
    Language("hr", "Croatian", "Hrvatski"),
    Language("cs", "Czech", "Čeština"),
    Language("da", "Danish", "Dansk"),
    Language("nl", "Dutch", "Nederlands"),
    Language("en", "English", "English"),
    Language("eo", "Esperanto", "Esperanto"),
    Language("et", "Estonian", "Eesti"),
    Language("fil", "Filipino", "Filipino"),
    Language("fi", "Finnish", "Suomi"),
    Language("fr", "French", "Français"),
    Language("gl", "Galician", "Galego"),
    Language("ka", "Georgian", "ქართული"),
    Language("de", "German", "Deutsch"),
    Language("el", "Greek", "Ελληνικά"),
    Language("gu", "Gujarati", "ગુજરાતી"),
    Language("ht", "Haitian Creole", "Kreyòl ayisyen"),
    Language("ha", "Hausa", "Hausa"),
    Language("he", "Hebrew", "עברית"),
    Language("hi", "Hindi", "हिन्दी"),
    Language("hu", "Hungarian", "Magyar"),
    Language("is", "Icelandic", "Íslenska"),
    Language("id", "Indonesian", "Bahasa Indonesia"),
    Language("ga", "Irish", "Gaeilge"),
    Language("it", "Italian", "Italiano"),
    Language("ja", "Japanese", "日本語"),
    Language("kn", "Kannada", "ಕನ್ನಡ"),
    Language("kk", "Kazakh", "Қазақ тілі"),
    Language("km", "Khmer", "ខ្មែរ"),
    Language("ko", "Korean", "한국어"),
    Language("lo", "Lao", "ລາວ"),
    Language("lv", "Latvian", "Latviešu"),
    Language("lt", "Lithuanian", "Lietuvių"),
    Language("mk", "Macedonian", "Македонски"),
    Language("mg", "Malagasy", "Malagasy"),
    Language("ms", "Malay", "Bahasa Melayu"),
    Language("ml", "Malayalam", "മലയാളം"),
    Language("mt", "Maltese", "Malti"),
    Language("mr", "Marathi", "मराठी"),
    Language("mn", "Mongolian", "Монгол"),
    Language("ne", "Nepali", "नेपाली"),
    Language("no", "Norwegian", "Norsk"),
    Language("fa", "Persian", "فارسی"),
    Language("pl", "Polish", "Polski"),
    Language("pt", "Portuguese", "Português"),
    Language("pt-BR", "Portuguese (Brazil)", "Português (Brasil)"),
    Language("pa", "Punjabi", "ਪੰਜਾਬੀ"),
    Language("ro", "Romanian", "Română"),
    Language("ru", "Russian", "Русский"),
    Language("sr", "Serbian", "Српски"),
    Language("si", "Sinhala", "සිංහල"),
    Language("sk", "Slovak", "Slovenčina"),
    Language("sl", "Slovenian", "Slovenščina"),
    Language("so", "Somali", "Soomaali"),
    Language("es", "Spanish", "Español"),
    Language("sw", "Swahili", "Kiswahili"),
    Language("sv", "Swedish", "Svenska"),
    Language("ta", "Tamil", "தமிழ்"),
    Language("te", "Telugu", "తెలుగు"),
    Language("th", "Thai", "ไทย"),
    Language("tr", "Turkish", "Türkçe"),
    Language("uk", "Ukrainian", "Українська"),
    Language("ur", "Urdu", "اردو"),
    Language("uz", "Uzbek", "Oʻzbekcha"),
    Language("vi", "Vietnamese", "Tiếng Việt"),
    Language("cy", "Welsh", "Cymraeg"),
    Language("yi", "Yiddish", "ייִדיש"),
    Language("zu", "Zulu", "isiZulu"),
]

LANGUAGE_MAP: dict[str, Language] = {lang.code: lang for lang in LANGUAGES}
LANGUAGE_NAME_MAP: dict[str, str] = {lang.name.lower(): lang.code for lang in LANGUAGES}


def language_name(code: str | None) -> str:
    """Human-readable English name for a language code."""
    if not code:
        return "unknown"
    if code in LANGUAGE_MAP:
        return LANGUAGE_MAP[code].name
    return LANGUAGE_NAME_MAP.get(code.lower(), code)


def language_native(code: str | None) -> str:
    if not code:
        return ""
    lang = LANGUAGE_MAP.get(code)
    return lang.native if lang else (code or "")


def is_supported_language(code: str | None) -> bool:
    return bool(code) and code in LANGUAGE_MAP


# langdetect uses a handful of codes that differ from our catalog.
_DETECT_ALIASES: dict[str, str] = {
    "zh-cn": "zh-CN",
    "zh-tw": "zh-TW",
    "zh": "zh-CN",
    "pt-br": "pt-BR",
    "pt-pt": "pt",
    "nb": "no",
    "nn": "no",
    "iw": "he",
    "tl": "fil",
    "in": "id",
}


def normalize_language_code(raw: str | None) -> str | None:
    if not raw:
        return None
    lowered = raw.lower()
    if lowered in _DETECT_ALIASES:
        return _DETECT_ALIASES[lowered]
    if raw in LANGUAGE_MAP:
        return raw
    base = lowered.split("-")[0]
    if base in _DETECT_ALIASES:
        return _DETECT_ALIASES[base]
    if base in LANGUAGE_MAP:
        return base
    return None


def detect_language_details(text: str) -> tuple[str | None, float | None]:
    """Detect the source language and return (catalog code, confidence).

    ``langdetect`` returns one or more ranked candidates. We accept the first
    candidate that maps onto a language in our catalog and pass its probability
    through so the UI can show how confident the automatic detection was.
    Returns ``(None, None)`` when the text is too short or detection fails.
    """
    sample = re.sub(r"\s+", " ", text or "").strip()
    if len(sample) < 12 or detect_langs is None:
        return None, None
    # langdetect becomes slow on very long input; a representative sample is enough.
    sample = sample[:6000]
    try:
        results = detect_langs(sample)
    except Exception:
        return None, None
    for result in results[:3]:
        code = normalize_language_code(result.lang)
        if code:
            try:
                confidence = float(result.prob)
            except (AttributeError, TypeError, ValueError):
                confidence = None
            return code, confidence
    return None, None


def detect_language(text: str) -> str | None:
    """Best-effort source language detection. Returns a catalog code or None."""
    return detect_language_details(text)[0]


STYLES: list[dict[str, str]] = [
    {
        "id": "natural",
        "name": "Natural",
        "description": "Fluent, idiomatic prose that reads as if written in the target language.",
    },
    {
        "id": "formal",
        "name": "Formal",
        "description": "Polished, respectful register suited to business, legal, and official texts.",
    },
    {
        "id": "technical",
        "name": "Technical",
        "description": "Precise domain terminology with consistent, unambiguous phrasing.",
    },
    {
        "id": "literary",
        "name": "Literary",
        "description": "Expressive, rhythm-conscious prose that preserves voice and imagery.",
    },
    {
        "id": "concise",
        "name": "Concise",
        "description": "Tight, economical phrasing that removes redundancy without losing meaning.",
    },
]
STYLE_MAP = {style["id"]: style for style in STYLES}
