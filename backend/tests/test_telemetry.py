"""Regression tests for process-wide ONNX Runtime telemetry suppression."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import types
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
GUARD_VARS = ("ORT_DISABLE_TELEMETRY", "DO_NOT_TRACK", "HF_HUB_DISABLE_TELEMETRY")


def test_telemetry_guards_are_set_for_the_test_session():
    # conftest.py assigns these before any app module (and therefore before
    # onnxruntime/rapidocr) is imported in the pytest process.
    assert os.environ["ORT_DISABLE_TELEMETRY"] == "1"
    assert os.environ["DO_NOT_TRACK"] == "1"
    assert os.environ["HF_HUB_DISABLE_TELEMETRY"] == "1"


def test_disable_telemetry_events_is_called_before_rapidocr_initialization(monkeypatch):
    import onnxruntime

    from app.parsers import ocr

    calls: list[str] = []

    def fake_disable_telemetry_events() -> None:
        calls.append("disable_telemetry_events")

    monkeypatch.setattr(onnxruntime, "disable_telemetry_events", fake_disable_telemetry_events)

    fake_rapidocr = types.ModuleType("rapidocr")

    class FakeRapidOCR:
        def __init__(self) -> None:
            calls.append("RapidOCR.__init__")

        def __call__(self, image):  # pragma: no cover - inference is not part of this test
            raise AssertionError("OCR inference must not run while testing telemetry ordering")

    fake_rapidocr.RapidOCR = FakeRapidOCR
    monkeypatch.setitem(sys.modules, "rapidocr", fake_rapidocr)
    monkeypatch.setattr(ocr, "_RAPID_ENGINE", None)
    monkeypatch.setattr(ocr, "_RAPID_IMPORT_FAILED", False)

    engine = ocr._get_rapid_engine()

    assert isinstance(engine, FakeRapidOCR)
    # The telemetry disable call must happen first; only then may RapidOCR
    # construct the ONNX Runtime-backed OCR engine.
    assert calls == ["disable_telemetry_events", "RapidOCR.__init__"]


def test_disable_helper_is_safe_when_onnxruntime_api_is_missing_or_raises(monkeypatch):
    from app.telemetry import disable_onnxruntime_telemetry

    # Simulate an ONNX Runtime build without the disable API.
    monkeypatch.setitem(sys.modules, "onnxruntime", types.SimpleNamespace())
    assert disable_onnxruntime_telemetry() is False

    # Simulate an API that raises; telemetry cleanup must never break OCR.
    def boom() -> None:
        raise RuntimeError("telemetry API unavailable")

    monkeypatch.setitem(
        sys.modules,
        "onnxruntime",
        types.SimpleNamespace(disable_telemetry_events=boom),
    )
    assert disable_onnxruntime_telemetry() is False

    # And it reports success when the API works.
    called: list[bool] = []
    monkeypatch.setitem(
        sys.modules,
        "onnxruntime",
        types.SimpleNamespace(disable_telemetry_events=lambda: called.append(True)),
    )
    assert disable_onnxruntime_telemetry() is True
    assert called == [True]


def test_fresh_backend_import_exports_all_guards_itself(tmp_path: Path):
    """Importing the backend with a clean environment must set the guards itself."""
    env = {key: value for key, value in os.environ.items() if key not in GUARD_VARS}
    env["GLOSSARIA_DATA_DIR"] = str(tmp_path)
    code = (
        "import json, os\n"
        "import app.parsers.ocr\n"
        "print('__GLOSSARIA_GUARDS__' + json.dumps({key: os.environ.get(key) for key in "
        "['ORT_DISABLE_TELEMETRY', 'DO_NOT_TRACK', 'HF_HUB_DISABLE_TELEMETRY']}))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    markers = [
        line for line in result.stdout.splitlines() if line.startswith("__GLOSSARIA_GUARDS__")
    ]
    assert markers, f"guard output missing; stdout={result.stdout!r} stderr={result.stderr!r}"
    guards = json.loads(markers[-1][len("__GLOSSARIA_GUARDS__") :])
    assert guards == {
        "ORT_DISABLE_TELEMETRY": "1",
        "DO_NOT_TRACK": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
    }
