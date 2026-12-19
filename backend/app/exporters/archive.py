"""Safe ZIP helpers shared by in-place Office/EPUB exporters."""

from __future__ import annotations

import copy
import io
import zipfile
from pathlib import PurePosixPath

from app.exporters.base import ExporterError

MAX_ZIP_ENTRIES = 5000
MAX_ZIP_TOTAL_UNCOMPRESSED = 256 * 1024 * 1024
MAX_ZIP_ENTRY_UNCOMPRESSED = 128 * 1024 * 1024
MAX_ZIP_RATIO = 200


def _check_member_name(name: str) -> None:
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if normalized.startswith("/") or ".." in path.parts:
        raise ExporterError(
            "The original archive contains an unsafe member path, so it cannot be rebuilt safely."
        )


def open_archive(data: bytes) -> zipfile.ZipFile:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise ExporterError(f"The original file is not a valid ZIP-based document: {exc}") from exc
    infos = archive.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        archive.close()
        raise ExporterError("The original archive has too many entries to rebuild safely.")
    names: set[str] = set()
    total = 0
    total_compressed = 0
    for info in infos:
        _check_member_name(info.filename)
        if info.filename in names:
            archive.close()
            raise ExporterError("The original archive contains duplicate member names.")
        names.add(info.filename)
        if info.flag_bits & 0x1:
            archive.close()
            raise ExporterError("The original archive is encrypted and cannot be edited.")
        if info.file_size > MAX_ZIP_ENTRY_UNCOMPRESSED:
            archive.close()
            raise ExporterError("An entry in the original archive is too large to rebuild safely.")
        total += max(0, info.file_size)
        total_compressed += max(0, info.compress_size)
        if total > MAX_ZIP_TOTAL_UNCOMPRESSED:
            archive.close()
            raise ExporterError("The original archive is too large to rebuild safely.")
        if info.compress_size > 0 and info.file_size > 1024 * 1024:
            if info.file_size / info.compress_size > MAX_ZIP_RATIO:
                archive.close()
                raise ExporterError(
                    "The original archive looks like a compressed archive bomb and was not processed."
                )
    if total > 5 * 1024 * 1024 and total_compressed > 0:
        if total / total_compressed > MAX_ZIP_RATIO:
            archive.close()
            raise ExporterError(
                "The original archive looks like a compressed archive bomb and was not processed."
            )
    return archive


def rebuild_archive(
    data: bytes,
    replacements: dict[str, bytes],
    *,
    first_stored: tuple[str, ...] = (),
) -> bytes:
    """Copy every original entry and replace only the requested members."""
    with open_archive(data) as archive:
        infos = archive.infolist()
        if not infos:
            raise ExporterError("The original archive is empty.")
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as destination:
            written: set[str] = set()
            for name in first_stored:
                info = archive.getinfo(name)
                payload = replacements.get(name, archive.read(name))
                stored_info = copy.copy(info)
                stored_info.compress_type = zipfile.ZIP_STORED
                destination.writestr(stored_info, payload)
                written.add(name)
            for info in infos:
                if info.filename in written:
                    continue
                payload = replacements.get(info.filename, archive.read(info.filename))
                copied = copy.copy(info)
                destination.writestr(copied, payload)
                written.add(info.filename)
        return output.getvalue()
