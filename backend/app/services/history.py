"""SQLite persistence for saved translations, with search and edit updates."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from app.config import get_database_path
from app.models import OutputBlock, ParsedDocument, TranslationSettings
from app.parsers.base import document_text

_OUTPUT_BLOCKS = TypeAdapter(list[OutputBlock])


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _excerpt(text: str | None, limit: int = 200) -> str:
    value = re.sub(r"\s+", " ", text or "").strip()
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "…"


def translated_text_from_blocks(output_blocks: list[OutputBlock]) -> str:
    parts: list[str] = []
    for block in output_blocks:
        if block.status not in ("done", "kept"):
            continue
        if block.type == "table" and block.rows:
            parts.append("\n".join("\t".join(row) for row in block.rows))
        elif block.text:
            parts.append(block.text)
    return "\n\n".join(parts)


def output_summary(output_blocks: list[OutputBlock]) -> dict[str, int]:
    counts = {"done": 0, "kept": 0, "pending": 0, "translating": 0, "error": 0, "cancelled": 0}
    for block in output_blocks:
        counts[block.status] = counts.get(block.status, 0) + 1
    return counts


class HistoryStore:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path is not None else get_database_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._initialise()

    # -- connection / schema -------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.path), timeout=30.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _initialise(self) -> None:
        try:
            os.chmod(self.path.parent, 0o700)
        except OSError:
            pass
        with self._lock:
            connection = self._connect()
            try:
                connection.execute("PRAGMA journal_mode = WAL")
                connection.execute("PRAGMA synchronous = NORMAL")
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS translations (
                        id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        status TEXT NOT NULL,
                        error TEXT,
                        source_language TEXT,
                        target_language TEXT,
                        style TEXT,
                        provider TEXT,
                        model TEXT,
                        source_format TEXT,
                        default_export TEXT,
                        word_count INTEGER NOT NULL DEFAULT 0,
                        char_count INTEGER NOT NULL DEFAULT 0,
                        page_count INTEGER,
                        source_text TEXT NOT NULL DEFAULT '',
                        translated_text TEXT NOT NULL DEFAULT '',
                        document_json TEXT NOT NULL,
                        settings_json TEXT NOT NULL,
                        output_blocks_json TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_translations_updated
                        ON translations(updated_at DESC);
                    CREATE INDEX IF NOT EXISTS idx_translations_created
                        ON translations(created_at DESC);
                    CREATE TABLE IF NOT EXISTS batches (
                        id TEXT PRIMARY KEY,
                        title TEXT NOT NULL,
                        status TEXT NOT NULL,
                        error TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        settings_json TEXT NOT NULL,
                        documents_json TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_batches_updated
                        ON batches(updated_at DESC);
                    """
                )
                # Older databases predate the batch relationship columns.
                columns = {
                    row["name"]
                    for row in connection.execute("PRAGMA table_info(translations)").fetchall()
                }
                if "batch_id" not in columns:
                    connection.execute("ALTER TABLE translations ADD COLUMN batch_id TEXT")
                if "batch_index" not in columns:
                    connection.execute("ALTER TABLE translations ADD COLUMN batch_index INTEGER")
                connection.commit()
            finally:
                connection.close()
        for candidate in (self.path, Path(str(self.path) + "-wal"), Path(str(self.path) + "-shm")):
            try:
                if candidate.exists():
                    os.chmod(candidate, 0o600)
            except OSError:
                pass

    # -- helpers --------------------------------------------------------
    @staticmethod
    def _escape_like(value: str) -> str:
        return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    def _where(self, query: str | None) -> tuple[str, list[Any]]:
        if not query or not query.strip():
            return "", []
        escaped = self._escape_like(query.strip())
        clause = (
            " WHERE (title LIKE ? ESCAPE '\\' OR source_text LIKE ? ESCAPE '\\' "
            "OR translated_text LIKE ? ESCAPE '\\')"
        )
        pattern = f"%{escaped}%"
        return clause, [pattern, pattern, pattern]

    @staticmethod
    def _row_to_item(row: sqlite3.Row, *, excerpt: bool = False) -> dict[str, Any]:
        keys = row.keys()
        item: dict[str, Any] = {
            "id": row["id"],
            "title": row["title"],
            "status": row["status"],
            "source_language": row["source_language"],
            "target_language": row["target_language"],
            "style": row["style"],
            "provider": row["provider"],
            "model": row["model"],
            "source_format": row["source_format"],
            "default_export": row["default_export"],
            "word_count": row["word_count"] or 0,
            "char_count": row["char_count"] or 0,
            "page_count": row["page_count"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "batch_id": row["batch_id"] if "batch_id" in keys else None,
            "batch_index": row["batch_index"] if "batch_index" in keys else None,
        }
        if excerpt:
            item["excerpt_source"] = _excerpt(row["excerpt_source"])
            item["excerpt_translated"] = _excerpt(row["excerpt_translated"])
        else:
            item["excerpt_source"] = _excerpt(row["source_text"]) if "source_text" in keys else ""
            item["excerpt_translated"] = (
                _excerpt(row["translated_text"]) if "translated_text" in keys else ""
            )
        return item

    # -- CRUD -----------------------------------------------------------
    def create(
        self,
        *,
        record_id: str,
        document: ParsedDocument,
        settings: TranslationSettings,
        output_blocks: list[OutputBlock],
        title: str | None,
        provider_model: str | None = None,
        status: str = "running",
        error: str | None = None,
        batch_id: str | None = None,
        batch_index: int | None = None,
    ) -> dict[str, Any]:
        now = utc_now()
        source_text = document_text(document.blocks, include_code=True)
        translated_text = translated_text_from_blocks(output_blocks)
        resolved_title = (title or document.title or "Untitled translation").strip()[:250] or "Untitled translation"
        source_language = (
            settings.source_language
            if settings.source_language != "auto"
            else (document.detected_language or "auto")
        )
        with self._lock:
            connection = self._connect()
            try:
                connection.execute(
                    """
                    INSERT INTO translations (
                        id, title, created_at, updated_at, status, error, source_language,
                        target_language, style, provider, model, source_format, default_export,
                        word_count, char_count, page_count, source_text, translated_text,
                        document_json, settings_json, output_blocks_json, batch_id, batch_index
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record_id,
                        resolved_title,
                        now,
                        now,
                        status,
                        error,
                        source_language,
                        settings.target_language,
                        settings.style,
                        settings.provider,
                        provider_model or settings.model or "",
                        document.format,
                        document.default_export,
                        document.metadata.word_count,
                        document.metadata.char_count,
                        document.metadata.page_count,
                        source_text,
                        translated_text,
                        document.model_dump_json(),
                        settings.model_dump_json(),
                        _OUTPUT_BLOCKS.dump_json(output_blocks).decode("utf-8"),
                        batch_id,
                        batch_index,
                    ),
                )
                connection.commit()
            finally:
                connection.close()
        return self.get(record_id) or {}

    def list(self, query: str | None = None, *, limit: int = 30, offset: int = 0) -> tuple[list[dict[str, Any]], int]:
        limit = max(1, min(100, int(limit)))
        offset = max(0, int(offset))
        where, params = self._where(query)
        with self._lock:
            connection = self._connect()
            try:
                total = connection.execute(
                    f"SELECT COUNT(*) AS count FROM translations{where}", params
                ).fetchone()["count"]
                rows = connection.execute(
                    "SELECT id, title, status, source_language, target_language, style, provider, "
                    "model, source_format, default_export, word_count, char_count, page_count, "
                    "created_at, updated_at, batch_id, batch_index, "
                    "substr(source_text, 1, 400) AS excerpt_source, "
                    "substr(translated_text, 1, 400) AS excerpt_translated "
                    f"FROM translations{where} ORDER BY updated_at DESC, created_at DESC LIMIT ? OFFSET ?",
                    [*params, limit, offset],
                ).fetchall()
            finally:
                connection.close()
        return [self._row_to_item(row, excerpt=True) for row in rows], int(total)

    def get(self, record_id: str) -> dict[str, Any] | None:
        with self._lock:
            connection = self._connect()
            try:
                row = connection.execute(
                    "SELECT * FROM translations WHERE id = ?", (record_id,)
                ).fetchone()
            finally:
                connection.close()
        if row is None:
            return None
        item = self._row_to_item(row, excerpt=False)
        item["error"] = row["error"]
        item["settings"] = json.loads(row["settings_json"])
        item["document"] = json.loads(row["document_json"])
        item["output_blocks"] = json.loads(row["output_blocks_json"])
        return item

    def update(
        self,
        record_id: str,
        *,
        output_blocks: list[OutputBlock] | None = None,
        status: str | None = None,
        error: str | None = None,
        title: str | None = None,
        touch: bool = True,
    ) -> bool:
        with self._lock:
            connection = self._connect()
            try:
                row = connection.execute(
                    "SELECT id FROM translations WHERE id = ?", (record_id,)
                ).fetchone()
                if row is None:
                    return False
                updates: list[str] = []
                params: list[Any] = []
                if output_blocks is not None:
                    updates.append("output_blocks_json = ?")
                    params.append(
                        _OUTPUT_BLOCKS.dump_json(output_blocks).decode("utf-8")
                    )
                    updates.append("translated_text = ?")
                    params.append(translated_text_from_blocks(output_blocks))
                if status is not None:
                    updates.append("status = ?")
                    params.append(status)
                    updates.append("error = ?")
                    params.append(error)
                elif error is not None:
                    updates.append("error = ?")
                    params.append(error)
                if title is not None and title.strip():
                    updates.append("title = ?")
                    params.append(title.strip()[:250])
                if touch:
                    updates.append("updated_at = ?")
                    params.append(utc_now())
                if not updates:
                    return True
                params.append(record_id)
                connection.execute(
                    f"UPDATE translations SET {', '.join(updates)} WHERE id = ?", params
                )
                connection.commit()
                return True
            finally:
                connection.close()

    def delete(self, record_id: str) -> bool:
        with self._lock:
            connection = self._connect()
            try:
                cursor = connection.execute("DELETE FROM translations WHERE id = ?", (record_id,))
                connection.commit()
                return cursor.rowcount > 0
            finally:
                connection.close()

    # -- batches / queues ----------------------------------------------
    def create_batch(
        self,
        *,
        batch_id: str,
        title: str,
        settings: TranslationSettings,
        documents: list[dict[str, Any]],
        status: str = "running",
        error: str | None = None,
    ) -> dict[str, Any] | None:
        now = utc_now()
        with self._lock:
            connection = self._connect()
            try:
                connection.execute(
                    """
                    INSERT INTO batches (
                        id, title, status, error, created_at, updated_at,
                        settings_json, documents_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        batch_id,
                        title.strip()[:250] or "Document queue",
                        status,
                        error,
                        now,
                        now,
                        settings.model_dump_json(),
                        json.dumps(documents, ensure_ascii=False, separators=(",", ":")),
                    ),
                )
                connection.commit()
            finally:
                connection.close()
        return self.get_batch(batch_id)

    def update_batch(
        self,
        batch_id: str,
        *,
        status: str | None = None,
        error: str | None = None,
        title: str | None = None,
        documents: list[dict[str, Any]] | None = None,
        touch: bool = True,
    ) -> bool:
        with self._lock:
            connection = self._connect()
            try:
                row = connection.execute("SELECT id FROM batches WHERE id = ?", (batch_id,)).fetchone()
                if row is None:
                    return False
                updates: list[str] = []
                params: list[Any] = []
                if status is not None:
                    updates.append("status = ?")
                    params.append(status)
                    updates.append("error = ?")
                    params.append(error)
                elif error is not None:
                    updates.append("error = ?")
                    params.append(error)
                if title is not None and title.strip():
                    updates.append("title = ?")
                    params.append(title.strip()[:250])
                if documents is not None:
                    updates.append("documents_json = ?")
                    params.append(
                        json.dumps(documents, ensure_ascii=False, separators=(",", ":"))
                    )
                if touch:
                    updates.append("updated_at = ?")
                    params.append(utc_now())
                if not updates:
                    return True
                params.append(batch_id)
                connection.execute(
                    f"UPDATE batches SET {', '.join(updates)} WHERE id = ?", params
                )
                connection.commit()
                return True
            finally:
                connection.close()

    def get_batch(self, batch_id: str) -> dict[str, Any] | None:
        with self._lock:
            connection = self._connect()
            try:
                row = connection.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
            finally:
                connection.close()
        if row is None:
            return None
        try:
            documents = json.loads(row["documents_json"])
        except Exception:
            documents = []
        try:
            settings = json.loads(row["settings_json"])
        except Exception:
            settings = {}
        return {
            "id": row["id"],
            "title": row["title"],
            "status": row["status"],
            "error": row["error"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "settings": settings,
            "documents": documents if isinstance(documents, list) else [],
        }

    def retained_batch_sources(self) -> set[str]:
        """Source tokens referenced by queues whose original is still staged."""
        with self._lock:
            connection = self._connect()
            try:
                rows = connection.execute("SELECT documents_json FROM batches").fetchall()
            finally:
                connection.close()
        retained: set[str] = set()
        for row in rows:
            documents = json.loads(row["documents_json"])
            for item in documents:
                if item.get("source_id") and not item.get("history_id"):
                    retained.add(item["source_id"])
        return retained

    def mark_interrupted_batches(self) -> int:
        """Mark queues left running by a crash as cancelled after a restart."""
        with self._lock:
            connection = self._connect()
            try:
                rows = connection.execute(
                    "SELECT id, documents_json FROM batches WHERE status = 'running'"
                ).fetchall()
                for row in rows:
                    try:
                        documents = json.loads(row["documents_json"])
                    except Exception:
                        documents = []
                    if not isinstance(documents, list):
                        documents = []
                    for item in documents:
                        if isinstance(item, dict) and item.get("state") in (
                            "queued",
                            "parsing",
                            "translating",
                        ):
                            item["state"] = "cancelled"
                            item["error"] = "The queue was interrupted by a server restart."
                            job_id = item.get("history_id") or item.get("job_id")
                            if job_id:
                                job = connection.execute(
                                    "SELECT status, error, output_blocks_json FROM translations WHERE id = ?",
                                    (job_id,),
                                ).fetchone()
                                if job:
                                    if job["status"] == "completed":
                                        item["state"], item["error"] = "completed", None
                                    elif job["status"] in ("partial", "error"):
                                        item["state"], item["error"] = "failed", job["error"]
                                    try:
                                        output = json.loads(job["output_blocks_json"])
                                        item["translated_blocks"] = sum(block["status"] == "done" for block in output)
                                    except (TypeError, KeyError, ValueError):
                                        pass
                    completed = bool(documents) and all(
                        isinstance(item, dict) and item.get("state") == "completed"
                        for item in documents
                    )
                    connection.execute(
                        "UPDATE batches SET status = ?, error = ?, documents_json = ?, updated_at = ? "
                        "WHERE id = ?",
                        (
                            "completed" if completed else "cancelled",
                            None if completed else "The queue was interrupted by a server restart. Retry failed documents to continue.",
                            json.dumps(documents, ensure_ascii=False, separators=(",", ":")),
                            utc_now(),
                            row["id"],
                        ),
                    )
                connection.commit()
                return len(rows)
            finally:
                connection.close()

    def mark_interrupted(self) -> int:
        """On startup, mark records left 'running' by a crash as interrupted/cancelled."""
        with self._lock:
            connection = self._connect()
            try:
                rows = connection.execute(
                    "SELECT id, output_blocks_json FROM translations WHERE status = 'running'"
                ).fetchall()
                for row in rows:
                    try:
                        blocks = [OutputBlock.model_validate(item) for item in json.loads(row["output_blocks_json"])]
                    except Exception:
                        # Keep the stored data untouched if it cannot be parsed; only fix the status.
                        connection.execute(
                            "UPDATE translations SET status = 'cancelled', error = ?, updated_at = ? WHERE id = ?",
                            (
                                "The translation was interrupted by a server restart.",
                                utc_now(),
                                row["id"],
                            ),
                        )
                        continue
                    for block in blocks:
                        if block.status in ("pending", "translating"):
                            block.status = "cancelled"
                            block.error = "Interrupted by a server restart."
                    completed = all(block.status in ("done", "kept") for block in blocks)
                    connection.execute(
                        "UPDATE translations SET status = ?, error = ?, "
                        "output_blocks_json = ?, updated_at = ? WHERE id = ?",
                        (
                            "completed" if completed else "cancelled",
                            None if completed else "The translation was interrupted by a server restart. Retry unfinished blocks to continue.",
                            _OUTPUT_BLOCKS.dump_json(blocks).decode("utf-8"),
                            utc_now(),
                            row["id"],
                        ),
                    )
                connection.commit()
                return len(rows)
            finally:
                connection.close()
