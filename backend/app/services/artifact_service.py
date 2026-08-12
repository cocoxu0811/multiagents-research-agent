"""Persistent, session-scoped research artifact storage."""

from __future__ import annotations

import json
import mimetypes
import re
import shutil
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.config import get_settings


SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,120}$")


@dataclass(frozen=True)
class ArtifactRecord:
    artifact_id: str
    session_id: str
    name: str
    kind: str
    media_type: str
    size_bytes: int
    created_at: str
    step_id: int | None = None
    tool: str | None = None
    download_url: str | None = None


class ArtifactStore:
    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root or get_settings().artifact_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _validate_id(self, value: str, label: str) -> str:
        if not SAFE_ID.fullmatch(value):
            raise ValueError(f"Invalid {label}")
        return value

    def _session_dir(self, session_id: str) -> Path:
        self._validate_id(session_id, "session id")
        path = (self.root / session_id).resolve()
        if self.root not in path.parents:
            raise ValueError("Invalid session artifact path")
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _metadata_dir(self, session_id: str) -> Path:
        path = self._session_dir(session_id) / ".metadata"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _current_size(self, session_id: str) -> int:
        return sum(
            path.stat().st_size
            for path in self._session_dir(session_id).rglob("*")
            if path.is_file() and ".metadata" not in path.parts
        )

    def _check_quota(self, session_id: str, additional_bytes: int) -> None:
        limit = get_settings().artifact_max_session_mb * 1024 * 1024
        if self._current_size(session_id) + additional_bytes > limit:
            raise ValueError(
                f"Session artifact quota exceeded ({get_settings().artifact_max_session_mb} MB)"
            )

    def _write_metadata(self, record: ArtifactRecord, relative_path: str) -> None:
        payload = {**asdict(record), "relative_path": relative_path}
        meta_path = self._metadata_dir(record.session_id) / f"{record.artifact_id}.json"
        meta_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def save_json(
        self,
        session_id: str,
        artifact_id: str,
        data: Any,
        *,
        name: str,
        kind: str,
        step_id: int | None = None,
        tool: str | None = None,
    ) -> ArtifactRecord:
        self._validate_id(artifact_id, "artifact id")
        raw = json.dumps(data, ensure_ascii=False, default=str, indent=2).encode("utf-8")
        self._check_quota(session_id, len(raw))
        path = self._session_dir(session_id) / f"{artifact_id}.json"
        path.write_bytes(raw)
        record = ArtifactRecord(
            artifact_id=artifact_id,
            session_id=session_id,
            name=name,
            kind=kind,
            media_type="application/json",
            size_bytes=len(raw),
            created_at=datetime.now(UTC).isoformat(),
            step_id=step_id,
            tool=tool,
        )
        self._write_metadata(record, path.relative_to(self.root).as_posix())
        return record

    def register_existing(
        self,
        session_id: str,
        artifact_id: str,
        relative_path: str,
        *,
        name: str,
        kind: str = "sandbox_output",
        media_type: str | None = None,
        step_id: int | None = None,
        tool: str | None = None,
    ) -> ArtifactRecord:
        self._validate_id(artifact_id, "artifact id")
        path = (self.root / relative_path).resolve()
        session_dir = self._session_dir(session_id)
        if session_dir not in path.parents or not path.is_file():
            raise ValueError("Sandbox artifact is outside the session directory")
        record = ArtifactRecord(
            artifact_id=artifact_id,
            session_id=session_id,
            name=Path(name).name,
            kind=kind,
            media_type=media_type
            or mimetypes.guess_type(name)[0]
            or "application/octet-stream",
            size_bytes=path.stat().st_size,
            created_at=datetime.now(UTC).isoformat(),
            step_id=step_id,
            tool=tool,
        )
        self._write_metadata(record, path.relative_to(self.root).as_posix())
        return record

    def list(self, session_id: str) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        meta_dir = self._metadata_dir(session_id)
        for path in meta_dir.glob("*.json"):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
                payload.pop("relative_path", None)
                payload["download_url"] = (
                    f"/api/sessions/{session_id}/artifacts/"
                    f"{payload['artifact_id']}/download"
                )
                records.append(payload)
            except (OSError, ValueError, KeyError, json.JSONDecodeError):
                continue
        return sorted(records, key=lambda item: item.get("created_at", ""))

    def resolve(self, session_id: str, artifact_id: str) -> tuple[Path, dict[str, Any]]:
        self._validate_id(artifact_id, "artifact id")
        meta_path = self._metadata_dir(session_id) / f"{artifact_id}.json"
        if not meta_path.is_file():
            raise FileNotFoundError(artifact_id)
        metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        path = (self.root / metadata["relative_path"]).resolve()
        if self._session_dir(session_id) not in path.parents or not path.is_file():
            raise FileNotFoundError(artifact_id)
        return path, metadata

    def delete_session(self, session_id: str) -> None:
        shutil.rmtree(self._session_dir(session_id), ignore_errors=True)

    def cleanup_expired(self) -> int:
        cutoff = time.time() - get_settings().artifact_retention_hours * 3600
        removed = 0
        if not self.root.exists():
            return removed
        for path in self.root.iterdir():
            if path.is_dir() and path.stat().st_mtime < cutoff:
                shutil.rmtree(path, ignore_errors=True)
                removed += 1
        return removed


artifact_store = ArtifactStore()
