"""Shared Pydantic models for Glossaria's parsing, translation, and export layers."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

BlockType = Literal[
    "heading",
    "paragraph",
    "list_item",
    "table",
    "code",
    "subtitle",
    "quote",
    "key_value",
    "caption",
]
BlockStatus = Literal["pending", "translating", "done", "error", "cancelled", "kept"]


class GlossaryTerm(BaseModel):
    """A single glossary instruction enforced across the whole document."""

    source: str = Field(min_length=1, max_length=300)
    target: str = Field(default="", max_length=300)
    do_not_translate: bool = False

    @field_validator("source", "target")
    @classmethod
    def _strip(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def _validate_translation(self) -> "GlossaryTerm":
        if not self.do_not_translate and not self.target:
            raise ValueError("target is required unless do_not_translate is true")
        return self


class TranslationSettings(BaseModel):
    provider: str = "deepseek"
    model: str | None = None
    source_language: str = "auto"
    target_language: str = Field(min_length=2, max_length=12)
    style: Literal["natural", "formal", "technical", "literary", "concise"] = "natural"
    glossary: list[GlossaryTerm] = Field(default_factory=list, max_length=300)
    chunk_chars: int = Field(default=2800, ge=400, le=12000)
    context_chars: int = Field(default=700, ge=0, le=3000)


class Block(BaseModel):
    """A structure-preserving block in the intermediate document representation."""

    model_config = ConfigDict(extra="allow")

    id: str
    type: BlockType = "paragraph"
    text: str = ""
    rows: list[list[str]] | None = None
    level: int | None = None
    ordered: bool | None = None
    start: str | None = None
    end: str | None = None
    key_path: str | None = None
    translatable: bool = True
    attrs: dict[str, Any] = Field(default_factory=dict)


class OutputBlock(Block):
    """A block in the translated document, carrying its live translation status."""

    status: BlockStatus = "pending"
    error: str | None = None


class DocumentMetadata(BaseModel):
    format_label: str = ""
    page_count: int | None = None
    page_count_estimated: bool = False
    word_count: int = 0
    char_count: int = 0
    block_count: int = 0
    translatable_block_count: int = 0
    table_count: int = 0
    encoding: str | None = None


class ParsedDocument(BaseModel):
    format: str
    filename: str | None = None
    title: str | None = None
    blocks: list[Block] = Field(default_factory=list)
    metadata: DocumentMetadata = Field(default_factory=DocumentMetadata)
    warnings: list[str] = Field(default_factory=list)
    detected_language: str | None = None
    detected_language_confidence: float | None = None
    default_export: str = "txt"
    # Opaque, exporter-specific source information (structured trees, PO entries, sheet names…).
    source_data: dict[str, Any] | None = None
    # Server-generated id for the retained original file (staged upload or saved job source).
    source_id: str | None = None


class CreateJobRequest(BaseModel):
    document: ParsedDocument
    settings: TranslationSettings
    title: str | None = None


class RetryRequest(BaseModel):
    block_indices: list[int] | None = None


class HistoryUpdate(BaseModel):
    output_blocks: list[OutputBlock] | None = None
    title: str | None = None


class ProviderUpdate(BaseModel):
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None
    clear_api_key: bool = False


class ProviderTestRequest(BaseModel):
    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None


class ExportRequest(BaseModel):
    format: str
    job_id: str | None = None
    document: ParsedDocument | None = None
    output_blocks: list[OutputBlock] | None = None
    title: str | None = None
    target_language: str | None = None


class HistoryItem(BaseModel):
    id: str
    title: str
    status: str
    source_language: str | None = None
    target_language: str | None = None
    style: str | None = None
    provider: str | None = None
    model: str | None = None
    source_format: str | None = None
    default_export: str | None = None
    word_count: int = 0
    char_count: int = 0
    page_count: int | None = None
    created_at: str
    updated_at: str
    excerpt_source: str = ""
    excerpt_translated: str = ""


class HistoryRecord(HistoryItem):
    settings: TranslationSettings
    document: ParsedDocument
    output_blocks: list[OutputBlock]
    error: str | None = None
