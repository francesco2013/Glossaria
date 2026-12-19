"""SRT and WebVTT subtitle parsers that keep cues and timestamps intact."""

from __future__ import annotations

import html
import re

from app.models import Block
from app.parsers.base import ParserError, RawParse, register_parser
from app.parsers.utils import clean_text, decode_bytes

_TS_RE = re.compile(r"^(?:(\d{1,3}):)?(\d{1,2}):(\d{2})[,.](\d{1,3})$")
_TAG_RE = re.compile(r"<[^>]+>")
_ASS_RE = re.compile(r"\{\\[^}]*\}")
_VOICE_RE = re.compile(r"<v(?:\.[^\s>]+)?\s+([^>]+)>", re.IGNORECASE)
_SRT_TIMING_RE = re.compile(r"^\s*(\S+)\s*-->\s*(\S+)(?:\s+.*)?$")
_VTT_TIMING_RE = re.compile(r"^\s*(\S+)\s*-->\s*(\S+)(?:\s+.*)?$")


def _parse_timestamp(value: str) -> str:
    match = _TS_RE.match(value.strip())
    if not match:
        raise ValueError(f"invalid timestamp '{value.strip()}'")
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2))
    seconds = int(match.group(3))
    millis = int(match.group(4).ljust(3, "0")[:3])
    if minutes >= 60 or seconds >= 60:
        raise ValueError(f"invalid timestamp '{value.strip()}'")
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"


def _clean_cue_text(lines: list[str], *, vtt: bool = False) -> str:
    raw = "\n".join(lines)
    if vtt:
        raw = _VOICE_RE.sub(lambda m: html.unescape(m.group(1)).strip() + ": ", raw)
        raw = _TAG_RE.sub("", raw)
    else:
        raw = _TAG_RE.sub("", raw)
    raw = _ASS_RE.sub("", raw)
    raw = html.unescape(raw).replace("\u00a0", " ")
    cleaned_lines: list[str] = []
    for line in raw.split("\n"):
        line = re.sub(r"[ \t]+", " ", line).strip()
        if line:
            cleaned_lines.append(line)
    return clean_text("\n".join(cleaned_lines))


def _parse_srt(text: str) -> list[Block]:
    blocks: list[Block] = []
    chunks = re.split(r"\n[ \t]*\n+", text.replace("\r\n", "\n").replace("\r", "\n").strip())
    cue_index = 0
    for chunk_index, chunk in enumerate(chunks, start=1):
        lines = chunk.split("\n")
        if not any(line.strip() for line in lines):
            continue
        timing_pos = None
        for i, line in enumerate(lines):
            if "-->" in line:
                timing_pos = i
                break
        if timing_pos is None:
            snippet = " ".join(chunk.split())[:80]
            raise ParserError(
                f"Could not parse SRT cue {chunk_index}: missing timing line near \"{snippet}\"."
            )
        match = _SRT_TIMING_RE.match(lines[timing_pos])
        if not match:
            raise ParserError(
                f"Could not parse SRT cue {chunk_index}: invalid timing line \"{lines[timing_pos].strip()}\"."
            )
        try:
            start = _parse_timestamp(match.group(1))
            end = _parse_timestamp(match.group(2))
        except ValueError as exc:
            raise ParserError(f"Could not parse SRT cue {chunk_index}: {exc}.") from exc
        body = _clean_cue_text(lines[timing_pos + 1 :])
        if not body:
            continue
        blocks.append(
            Block(
                id="",
                type="subtitle",
                text=body,
                start=start,
                end=end,
                translatable=True,
                attrs={"cue_index": cue_index},
            )
        )
        cue_index += 1
    if not blocks:
        raise ParserError("No readable subtitle cues were found in the SRT file.")
    return blocks


def _parse_vtt(text: str) -> list[Block]:
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").strip()
    # The first block is the WebVTT header and may contain metadata lines
    # (Kind, Language, …). It is skipped as a whole.
    raw_blocks = re.split(r"\n[ \t]*\n+", text)
    if not raw_blocks or not raw_blocks[0].lstrip().startswith("WEBVTT"):
        raise ParserError("Could not read the WebVTT file: missing the WEBVTT header.")
    chunks = raw_blocks[1:]
    blocks: list[Block] = []
    cue_index = 0
    for chunk_index, chunk in enumerate(chunks, start=1):
        chunk = chunk.strip("\n")
        if not chunk.strip():
            continue
        chunk_lines = chunk.split("\n")
        first = chunk_lines[0].strip()
        if first.startswith(("NOTE", "STYLE", "REGION")):
            continue
        timing_pos = None
        for i, line in enumerate(chunk_lines[:3]):
            if "-->" in line:
                timing_pos = i
                break
        if timing_pos is None:
            snippet = " ".join(chunk.split())[:80]
            raise ParserError(
                f"Could not parse WebVTT cue {chunk_index}: missing timing line near \"{snippet}\"."
            )
        match = _VTT_TIMING_RE.match(chunk_lines[timing_pos])
        if not match:
            raise ParserError(
                f"Could not parse WebVTT cue {chunk_index}: invalid timing line \"{chunk_lines[timing_pos].strip()}\"."
            )
        try:
            start = _parse_timestamp(match.group(1))
            end = _parse_timestamp(match.group(2))
        except ValueError as exc:
            raise ParserError(f"Could not parse WebVTT cue {chunk_index}: {exc}.") from exc
        body = _clean_cue_text(chunk_lines[timing_pos + 1 :], vtt=True)
        if not body:
            continue
        blocks.append(
            Block(
                id="",
                type="subtitle",
                text=body,
                start=start,
                end=end,
                translatable=True,
                attrs={"cue_index": cue_index},
            )
        )
        cue_index += 1
    if not blocks:
        raise ParserError("No readable subtitle cues were found in the WebVTT file.")
    return blocks


@register_parser("srt")
def parse_srt(data: bytes, filename: str | None) -> RawParse:
    text, encoding = decode_bytes(data)
    blocks = _parse_srt(text)
    return RawParse(blocks=blocks, encoding=encoding)


@register_parser("vtt")
def parse_vtt(data: bytes, filename: str | None) -> RawParse:
    text, encoding = decode_bytes(data)
    blocks = _parse_vtt(text)
    return RawParse(blocks=blocks, encoding=encoding)
