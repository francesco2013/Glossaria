"""Glossaria backend application package."""

from __future__ import annotations

import os

# These lines are deliberately the first executable code in the backend package:
# ONNX Runtime telemetry must be neutralised before anything can import
# onnxruntime or rapidocr. See app/telemetry.py for the details.
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")

from app.telemetry import disable_onnxruntime_telemetry  # noqa: E402

disable_onnxruntime_telemetry()

__version__ = "1.4.0"
