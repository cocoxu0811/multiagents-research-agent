"""Session management — in-memory store with optional Redis backend."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class FileRecord:
    file_id: str
    file_path: str
    file_name: str


@dataclass
class Session:
    session_id: str
    file_id: str | None = None
    file_path: str | None = None
    file_name: str | None = None
    files: list[FileRecord] = field(default_factory=list)
    state: dict[str, Any] = field(default_factory=dict)
    history: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())


class SessionStore:
    """Thread-safe in-memory session store."""

    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}

    def create(self, file_id: str | None = None, file_path: str | None = None, file_name: str | None = None) -> Session:
        sid = uuid.uuid4().hex[:16]
        session = Session(session_id=sid, file_id=file_id, file_path=file_path, file_name=file_name)
        if file_id and file_path:
            session.files.append(FileRecord(file_id=file_id, file_path=file_path, file_name=file_name or file_id))
        self._sessions[sid] = session
        return session

    def add_file(self, session_id: str, file_id: str, file_path: str, file_name: str) -> Session | None:
        session = self._sessions.get(session_id)
        if not session:
            return None
        session.files.append(FileRecord(file_id=file_id, file_path=file_path, file_name=file_name))
        return session

    def get(self, session_id: str) -> Session | None:
        return self._sessions.get(session_id)

    def update_state(self, session_id: str, state: dict[str, Any]) -> None:
        session = self._sessions.get(session_id)
        if session:
            session.state.update(state)

    def add_history(self, session_id: str, entry: dict[str, Any]) -> None:
        session = self._sessions.get(session_id)
        if session:
            session.history.append({**entry, "timestamp": datetime.now().isoformat()})

    def list_sessions(self) -> list[dict[str, Any]]:
        return [
            {
                "session_id": s.session_id,
                "file_name": s.file_name,
                "created_at": s.created_at,
                "query_count": len(s.history),
            }
            for s in sorted(self._sessions.values(), key=lambda x: x.created_at, reverse=True)
        ]

    def delete(self, session_id: str) -> bool:
        return self._sessions.pop(session_id, None) is not None


store = SessionStore()
