from __future__ import annotations

import app.languages as languages
from app.languages import (
    detect_language,
    detect_language_details,
    language_name,
    normalize_language_code,
)


def test_detect_language_details_returns_catalog_code_and_confidence():
    english = (
        "This is a clearly written English paragraph that should be easy for the detector "
        "to identify with a high degree of confidence."
    )
    code, confidence = detect_language_details(english)
    assert code == "en"
    assert confidence is not None
    assert 0 < confidence <= 1
    assert detect_language(english) == "en"
    assert language_name(code) == "English"

    spanish = (
        "Esta es una oración escrita en español para comprobar que la detección automática "
        "de idioma devuelve el código y la confianza correctos."
    )
    code, confidence = detect_language_details(spanish)
    assert code == "es"
    assert confidence is not None
    assert 0 < confidence <= 1
    assert language_name(code) == "Spanish"


def test_detect_language_details_handles_short_empty_and_unavailable_detector(monkeypatch):
    assert detect_language_details("") == (None, None)
    assert detect_language_details("Hi") == (None, None)
    assert detect_language("short") is None

    monkeypatch.setattr(languages, "detect_langs", None)
    assert detect_language_details("This text is long enough for detection, but the detector is unavailable.") == (
        None,
        None,
    )
    assert detect_language("This text is long enough for detection, but the detector is unavailable.") is None


def test_detection_aliases_map_to_supported_catalog_codes():
    assert normalize_language_code("zh-cn") == "zh-CN"
    assert normalize_language_code("zh-tw") == "zh-TW"
    assert normalize_language_code("pt-br") == "pt-BR"
    assert normalize_language_code("nb") == "no"
    assert normalize_language_code("iw") == "he"
    assert normalize_language_code("tl") == "fil"
    assert normalize_language_code("not-a-language") is None


def test_auto_detected_source_language_is_used_in_translation_prompt():
    from app.models import TranslationSettings
    from app.translators.prompts import build_system_prompt

    settings = TranslationSettings(source_language="auto", target_language="en")
    prompt = build_system_prompt(settings, detected_source="es")
    assert "auto-detected Spanish (es)" in prompt

    manual = TranslationSettings(source_language="es", target_language="en")
    manual_prompt = build_system_prompt(manual, detected_source="fr")
    assert "Spanish (es)" in manual_prompt
    assert "auto-detected French" not in manual_prompt
