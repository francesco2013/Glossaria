"""Process-wide telemetry guards for Glossaria's OCR/runtime dependencies.

ONNX Runtime bundles a native 1DS telemetry client that can upload usage events
to ``mobile.events.data.microsoft.com``. Glossaria is local-first, so ONNX
Runtime telemetry is switched off at two layers as early as possible:

* ``ORT_DISABLE_TELEMETRY=1`` is placed in the environment *before* ONNX Runtime
  is imported (the native runtime reads it during initialisation); and
* ``onnxruntime.disable_telemetry_events()`` is called once the module is loaded.

This module must stay dependency-free apart from the standard library (and the
optional guarded ``onnxruntime`` import) so it is safe to import at the very top
of backend startup, before parsers, RapidOCR, or ONNX Runtime are loaded.
"""

from __future__ import annotations

import os

# Must be present before importing onnxruntime. ``setdefault`` preserves an
# explicit caller override, while start.sh/tests force the value to "1".
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")

# Defence in depth for optional libraries that could be pulled in by OCR extras.
# RapidOCR itself has no telemetry or update check (its only network use is the
# model downloader for missing model files); these flags are harmless no-ops
# unless a dependency that understands them is installed and imported.
os.environ.setdefault("DO_NOT_TRACK", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


def disable_onnxruntime_telemetry() -> bool:
    """Call ``onnxruntime.disable_telemetry_events()`` safely.

    The import, attribute lookup, and call are all guarded so missing or older
    ONNX Runtime builds can never break parsing or OCR. The function is
    intentionally idempotent: it is called at backend startup and again right
    before RapidOCR initialises an ONNX Runtime session.

    Returns ``True`` when the disable API was found and invoked successfully.
    """
    try:
        import onnxruntime  # type: ignore[import-not-found]
    except Exception:
        return False
    disable_telemetry = getattr(onnxruntime, "disable_telemetry_events", None)
    if not callable(disable_telemetry):
        return False
    try:
        disable_telemetry()
    except Exception:
        return False
    return True
