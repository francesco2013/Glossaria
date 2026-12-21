"""Word-weighted, monotonic translation progress helpers."""

from __future__ import annotations

import re

from app.models import Block, OutputBlock
from app.parsers.base import count_words
from app.translators.chunker import Unit

_CLOSED_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


def block_word_count(block: Block | OutputBlock) -> int:
    """Count words in a block using the same rule as document metadata."""
    if block.type == "table" and block.rows:
        text = "\n".join("\t".join(cell for cell in row) for row in block.rows)
    else:
        text = block.text or ""
    return count_words(text)


def unit_word_count(unit: Unit) -> int:
    """Count source words in one translation unit."""
    if unit.kind == "table" and unit.rows:
        text = "\n".join("\t".join(cell for cell in row) for row in unit.rows)
    else:
        text = unit.text or ""
    return count_words(text)


def estimate_streamed_words(raw: str) -> int:
    """Estimate translated words streamed so far from a partial JSON reply.

    Ignores reasoning scratchpads (<think>...</think>), JSON object keys, and
    unit IDs so only actual translated text/table cell content is counted.
    """
    if not raw:
        return 0
    cleaned = _CLOSED_THINK_RE.sub("", raw)
    # If the model is still inside an unclosed <think> scratchpad, count 0.
    open_think = cleaned.find("<think>")
    if open_think != -1:
        cleaned = cleaned[:open_think]
    if not cleaned.strip():
        return 0

    total = 0
    n = len(cleaned)
    i = 0
    last_key: str | None = None

    while i < n:
        ch = cleaned[i]
        if ch != '"':
            if ch in "{},":
                # Leaving a key/value pair resets last_key only on object boundaries or commas
                # when not inside an array of rows. Keep last_key for array items (table rows).
                if ch in "{}":
                    last_key = None
            i += 1
            continue

        # Parse JSON string literal starting at i (may be unclosed at end of stream).
        i += 1
        chars: list[str] = []
        closed = False
        while i < n:
            c = cleaned[i]
            if c == "\\" and i + 1 < n:
                nxt = cleaned[i + 1]
                if nxt == "n":
                    chars.append("\n")
                elif nxt == "t":
                    chars.append("\t")
                elif nxt == "r":
                    chars.append(" ")
                else:
                    chars.append(nxt)
                i += 2
                continue
            if c == '"':
                closed = True
                i += 1
                break
            chars.append(c)
            i += 1

        literal = "".join(chars)

        if closed:
            # Look ahead past whitespace to see if this string is an object key.
            j = i
            while j < n and cleaned[j] in " \t\r\n":
                j += 1
            if j < n and cleaned[j] == ":":
                last_key = literal
                continue

        # Skip unit identifier values (e.g. "id": "b0").
        if last_key == "id":
            continue

        # Count words in translated text/table values (or fallback non-key strings).
        if last_key in (None, "text", "translation", "translated", "value", "rows", "table", "cells"):
            total += count_words(literal)

    return total


def compute_progress_percent(
    *,
    translated_words: int,
    total_words: int,
    done_blocks: int,
    total_blocks: int,
    status: str,
) -> int:
    """Compute reliable, word-weighted percentage (capped at 99% while running)."""
    if status == "completed":
        return 100
    if total_blocks <= 0:
        return 100 if status in ("completed", "partial", "cancelled", "error") else 0
    if done_blocks >= total_blocks:
        return 100

    if total_words > 0:
        clamped = max(0, min(translated_words, total_words))
        percent = round(clamped / total_words * 100)
    else:
        clamped = max(0, min(done_blocks, total_blocks))
        percent = round(clamped / total_blocks * 100)

    if status in ("running", "translating"):
        return max(0, min(99, percent))
    return max(0, min(100, percent))
