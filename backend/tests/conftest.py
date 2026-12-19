"""Shared pytest setup for the Glossaria backend tests."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

# Keep the module-level FastAPI app away from the real backend/data directory.
os.environ.setdefault("GLOSSARIA_DATA_DIR", tempfile.mkdtemp(prefix="glossaria-test-data-"))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def mock_ocr(monkeypatch):
    """Never spin up the real OCR model in unit tests."""
    monkeypatch.setattr(
        "app.parsers.images.ocr_image_paragraphs",
        lambda image: ["Recognized text from the image."],
    )
    monkeypatch.setattr(
        "app.parsers.pdf.ocr_image_paragraphs",
        lambda image: ["Scanned paragraph recovered by OCR."],
    )


@pytest.fixture
def tmp_data_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "data"
    directory.mkdir()
    return directory
