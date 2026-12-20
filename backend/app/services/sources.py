"""Local storage for original uploaded files tied to translation jobs."""

from __future__ import annotations

import os
import re
import tempfile
import time
import uuid
from pathlib import Path

_ID_RE = re.compile(r"^[a-f0-9]{32}$")


class SourceStoreError(Exception):
    """A user-facing source-file storage failure."""


class SourceStore:
    """Stages uploaded files and moves them next to their jobs.

    Files are addressed only by a server-generated 32-character hex id. User
    supplied filenames and paths are never used to construct storage paths.
    """

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.staged_dir = self.root / "staged"
        self.jobs_dir = self.root / "jobs"
        for directory in (self.root, self.staged_dir, self.jobs_dir):
            directory.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(directory, 0o700)
            except OSError:
                pass

    @staticmethod
    def _valid_id(value: str | None) -> bool:
        return bool(value and _ID_RE.fullmatch(value))

    def _path(self, directory: Path, value: str | None) -> Path | None:
        if not self._valid_id(value):
            return None
        candidate = directory / value  # type: ignore[operator]
        try:
            if candidate.resolve().parent != directory.resolve():
                return None
        except OSError:
            return None
        return candidate

    @staticmethod
    def _write_atomic(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".source-", suffix=".tmp", dir=str(path.parent))
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        finally:
            if os.path.exists(temporary):
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

    def stage(self, data: bytes) -> str:
        token = uuid.uuid4().hex
        target = self._path(self.staged_dir, token)
        if target is None:  # pragma: no cover - defensive
            raise SourceStoreError("Could not allocate local source storage.")
        self._write_atomic(target, data)
        return token

    def discard_staged(self, source_id: str | None) -> None:
        path = self._path(self.staged_dir, source_id)
        if path is not None:
            try:
                path.unlink()
            except OSError:
                pass

    def read_staged(self, source_id: str | None) -> bytes | None:
        path = self._path(self.staged_dir, source_id)
        if path is None or not path.is_file():
            return None
        try:
            return path.read_bytes()
        except OSError:
            return None

    def claim(self, source_id: str | None, job_id: str) -> bool:
        """Attach a staged file (or copy an existing job's file) to a new job."""
        if not self._valid_id(job_id):
            return False
        target = self._path(self.jobs_dir, job_id)
        if target is None:  # pragma: no cover - defensive
            return False
        staged = self._path(self.staged_dir, source_id)
        if staged is not None and staged.is_file():
            try:
                os.replace(staged, target)
                os.chmod(target, 0o600)
                return True
            except OSError:
                return False
        existing = self._path(self.jobs_dir, source_id)
        if existing is not None and existing.is_file():
            try:
                self._write_atomic(target, existing.read_bytes())
                return True
            except OSError:
                return False
        return False

    def read(self, job_id: str | None) -> bytes | None:
        path = self._path(self.jobs_dir, job_id)
        if path is None or not path.is_file():
            return None
        try:
            return path.read_bytes()
        except OSError:
            return None

    def delete(self, job_id: str | None) -> bool:
        path = self._path(self.jobs_dir, job_id)
        if path is None:
            return False
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return False
        except OSError:
            return False

    def cleanup_staging(self, *, max_age_seconds: float = 24 * 60 * 60, retained: set[str] | None = None) -> int:
        removed = 0
        retained = retained or set()
        cutoff = time.time() - max_age_seconds
        try:
            entries = list(self.staged_dir.iterdir())
        except OSError:
            return 0
        for entry in entries:
            if not entry.is_file() or entry.name in retained:
                continue
            try:
                if entry.stat().st_mtime < cutoff:
                    entry.unlink()
                    removed += 1
            except OSError:
                continue
        return removed
