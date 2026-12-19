"""Shared text/list helpers for exporters."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.models import Block

_RTL_LANGUAGES = {"ar", "he", "fa", "ur", "yi", "ps", "sd", "ug", "dv"}


def is_rtl_language(code: str | None) -> bool:
    return bool(code) and code.split("-")[0].lower() in _RTL_LANGUAGES


@dataclass
class ListCounter:
    """Tracks ordered-list numbering across consecutive list items, by nesting level."""

    counters: dict[int, int] = field(default_factory=dict)

    def reset(self) -> None:
        self.counters.clear()

    def marker(self, block: Block) -> str:
        level = max(1, int(block.level or 1))
        if block.ordered:
            count = self.counters.get(level, 0) + 1
            self.counters[level] = count
            for key in [key for key in self.counters if key > level]:
                del self.counters[key]
            return f"{count}."
        for key in [key for key in self.counters if key >= level]:
            del self.counters[key]
        return "•"


def table_rows(block: Block) -> list[list[str]]:
    rows: list[list[str]] = []
    for row in block.rows or []:
        rows.append([str(cell) for cell in row])
    if rows:
        width = max(len(row) for row in rows)
        rows = [row + [""] * (width - len(row)) for row in rows]
    return rows


def table_text(block: Block, delimiter: str = " | ") -> str:
    return "\n".join(delimiter.join(cell.replace("\n", " ") for cell in row) for row in table_rows(block))


def timestamp_for_subtitle(value: str | None, *, sep: str = ".") -> str | None:
    if not value:
        return None
    text = str(value).strip().replace(",", ".")
    # Normalize to HH:MM:SS.mmm, accepting MM:SS.mmm and missing fractional digits.
    match = re.match(r"^(?:(\d{1,3}):)?(\d{1,2}):(\d{1,2})(?:\.(\d{1,3}))?$", text)
    if not match:
        return None
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2))
    seconds = int(match.group(3))
    millis = int((match.group(4) or "0").ljust(3, "0")[:3])
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{sep}{millis:03d}"


def subtitle_time_range(block: Block, *, sep: str = ".") -> str | None:
    start = timestamp_for_subtitle(block.start, sep=sep)
    end = timestamp_for_subtitle(block.end, sep=sep)
    if start and end:
        return f"{start} --> {end}"
    if start:
        return start
    return None


def heading_marker(level: int | None) -> str:
    return "#" * max(1, min(6, int(level or 1)))


def safe_language(code: str | None) -> str:
    return re.sub(r"[^A-Za-z0-9-]", "", code or "") or "en"


def distribute_text(segments: list[str], translated: str) -> list[str]:
    """Split translated text across existing formatted text segments.

    In-place exporters keep original runs/text nodes (and therefore their
    bold/italic/colour/link styling). This helper assigns the translation
    across those segments in proportion to the original segment lengths,
    preferring whitespace boundaries so words are not split when possible.
    """
    if not segments:
        return []
    if len(segments) == 1:
        return [translated]
    weights = [max(1, len(segment.strip())) if segment.strip() else 0 for segment in segments]
    total_weight = sum(weights)
    if total_weight <= 0:
        weights = [1] * len(segments)
        total_weight = len(segments)
    boundaries = [0]
    cumulative = 0
    length = len(translated)
    window = max(1, min(24, max(1, length // 12)))
    for weight in weights[:-1]:
        cumulative += weight
        target = round(cumulative / total_weight * length)
        lower = boundaries[-1]
        upper = length
        if target < lower:
            target = lower
        if target > upper:
            target = upper
        best = target
        for delta in range(window + 1):
            right = target + delta
            if right < upper and translated[right - 1 : right].isspace():
                best = right
                break
            left = target - delta
            if left > lower and translated[left - 1 : left].isspace():
                best = left
                break
        boundaries.append(max(boundaries[-1], min(upper, best)))
    boundaries.append(length)
    return [translated[boundaries[index] : boundaries[index + 1]] for index in range(len(segments))]
