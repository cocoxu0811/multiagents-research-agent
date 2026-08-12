"""FastAPI routes — REST endpoints and WebSocket for the research agent."""

from __future__ import annotations

import json
import traceback
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from langgraph.types import Command

from app.api.schemas import (
    AnalysisResult,
    ExcelSelectionRequest,
    ExcelSelectionResponse,
    SessionFileInfo,
    SessionInfo,
    UploadResponse,
)
from app.research.graph import recursion_limit, research_graph
from app.research.state import ResearchState
from app.services.cache_service import analysis_cache
from app.services.artifact_service import artifact_store
from app.services.excel_service import (
    configure_excel_load,
    inspect_excel_workbook,
)
from app.services.file_service import save_upload
from app.services.session_service import Session, store
from app.services.workspace_service import (
    WorkspaceFile,
    get_workspace,
    reset_workspace,
)
from app.tools.db_tools import clear_connection_cache, inspect_schema

router = APIRouter()


def _session_files(session: Session) -> list[WorkspaceFile]:
    if session.files:
        return [
            WorkspaceFile(file_id=f.file_id, file_path=f.file_path, file_name=f.file_name)
            for f in session.files
        ]
    if session.file_path:
        return [
            WorkspaceFile(
                file_id=session.file_id or "f0",
                file_path=session.file_path,
                file_name=session.file_name or "unknown",
            )
        ]
    return []


def _file_infos(session: Session) -> list[SessionFileInfo]:
    return [SessionFileInfo(file_id=f.file_id, file_name=f.file_name) for f in session.files]


def _inspect_file(file_path: str) -> tuple[dict[str, Any], dict | None]:
    """Parse a newly uploaded file: schema preview + optional workbook manifest."""
    workbook = None
    if Path(file_path).suffix.lower() == ".xlsx":
        workbook = inspect_excel_workbook(file_path)
    schema_raw = inspect_schema.invoke({"file_path": file_path})
    schema_preview = json.loads(schema_raw)
    if "error" in schema_preview:
        raise ValueError(schema_preview["error"])
    return schema_preview, workbook


# ----- REST endpoints -----

@router.post("/upload", response_model=UploadResponse)
async def upload_file(file: UploadFile):
    """Upload a data file and create a research session."""
    try:
        file_id, file_path = await save_upload(file)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    try:
        schema_preview, workbook = _inspect_file(file_path)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"无法解析数据文件：{exc}") from exc

    session = store.create(
        file_id=file_id,
        file_path=file_path,
        file_name=file.filename,
    )
    if workbook is not None:
        store.update_state(session.session_id, {"workbook": workbook})

    return UploadResponse(
        session_id=session.session_id,
        file_id=file_id,
        file_name=file.filename or "unknown",
        schema_preview=schema_preview,
        workbook=workbook,
        files=_file_infos(session),
    )


@router.post("/sessions/{session_id}/files", response_model=UploadResponse)
async def add_session_file(session_id: str, file: UploadFile):
    """Add another data file to an existing session (enables cross-file analysis)."""
    session = store.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    try:
        file_id, file_path = await save_upload(file)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    try:
        schema_preview, workbook = _inspect_file(file_path)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"无法解析数据文件：{exc}") from exc

    store.add_file(session_id, file_id, file_path, file.filename or file_id)
    reset_workspace(session_id)

    return UploadResponse(
        session_id=session_id,
        file_id=file_id,
        file_name=file.filename or "unknown",
        schema_preview=schema_preview,
        workbook=workbook,
        files=_file_infos(session),
    )


@router.get("/sessions", response_model=list[SessionInfo])
async def list_sessions():
    return store.list_sessions()


@router.get("/sessions/{session_id}")
async def get_session(session_id: str):
    session = store.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return {
        "session_id": session.session_id,
        "file_name": session.file_name,
        "files": [f.__dict__ for f in session.files],
        "created_at": session.created_at,
        "history": session.history,
        "workbook": session.state.get("workbook"),
    }


@router.get("/sessions/{session_id}/artifacts")
async def list_session_artifacts(session_id: str):
    if not store.get(session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    return {"artifacts": artifact_store.list(session_id)}


@router.get("/sessions/{session_id}/artifacts/{artifact_id}/download")
async def download_session_artifact(session_id: str, artifact_id: str):
    if not store.get(session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        path, metadata = artifact_store.resolve(session_id, artifact_id)
    except (FileNotFoundError, ValueError):
        raise HTTPException(status_code=404, detail="Artifact not found")
    return FileResponse(
        path,
        media_type=metadata.get("media_type", "application/octet-stream"),
        filename=metadata.get("name", path.name),
    )


@router.delete("/sessions/{session_id}/artifacts")
async def clear_session_artifacts(session_id: str):
    if not store.get(session_id):
        raise HTTPException(status_code=404, detail="Session not found")
    artifact_store.delete_session(session_id)
    return {"status": "cleared"}


@router.put(
    "/sessions/{session_id}/excel-selection",
    response_model=ExcelSelectionResponse,
)
async def update_excel_selection(
    session_id: str,
    request: ExcelSelectionRequest,
):
    """Select the worksheet and header layout used for analysis."""
    session = store.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # Locate the target file: explicit file_id, or the first .xlsx in the session
    target = None
    for f in _session_files(session):
        if request.file_id and f.file_id == request.file_id:
            target = f
            break
        if not request.file_id and Path(f.file_path).suffix.lower() == ".xlsx":
            target = f
            break
    if target is None or Path(target.file_path).suffix.lower() != ".xlsx":
        raise HTTPException(status_code=400, detail="No matching .xlsx file in this session")

    try:
        configure_excel_load(
            target.file_path,
            sheet_name=request.sheet_name,
            header_row=request.header_row,
            header_depth=request.header_depth,
        )
        clear_connection_cache(target.file_path)
        reset_workspace(session_id)
        analysis_cache.clear()

        schema_raw = inspect_schema.invoke({"file_path": target.file_path})
        schema_preview = json.loads(schema_raw)
        if "error" in schema_preview:
            raise ValueError(schema_preview["error"])

        workbook = inspect_excel_workbook(target.file_path)
        store.update_state(session_id, {"workbook": workbook})
        return ExcelSelectionResponse(
            schema_preview=schema_preview,
            workbook=workbook,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=f"无法读取所选工作表：{exc}",
        ) from exc


@router.get("/cache/stats")
async def cache_stats():
    """Return cache hit/miss statistics."""
    return analysis_cache.get_stats()


@router.post("/cache/clear")
async def cache_clear():
    """Clear all caches."""
    analysis_cache.clear()
    return {"status": "cleared"}


# ----- Research execution -----

def _initial_state(session_id: str, query: str, run_id: str) -> ResearchState:
    return {
        "user_query": query,
        "session_id": session_id,
        "run_id": run_id,
        "catalog": {},
        "plan": [],
        "current_index": 0,
        "replan_count": 0,
        "step_results": [],
        "artifacts": {},
        "route": "",
        "approval_decision": None,
        "evidence": [],
        "chart_specs": [],
        "report": None,
        "error": None,
    }


def _run_config(session_id: str, run_id: str, emit=None) -> dict:
    config: dict[str, Any] = {
        "configurable": {"thread_id": f"{session_id}:{run_id}"},
        "recursion_limit": recursion_limit(),
    }
    if emit is not None:
        config["configurable"]["emit"] = emit
    return config


# ----- WebSocket streaming endpoint -----

@router.websocket("/ws/analyze/{session_id}")
async def analyze_ws(websocket: WebSocket, session_id: str):
    """WebSocket endpoint streaming plan / step / chart / report events."""
    await websocket.accept()
    session = store.get(session_id)

    if not session or not _session_files(session):
        await websocket.send_json({"event": "error", "agent": None, "data": "Invalid session or no file uploaded"})
        await websocket.close()
        return

    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            query = msg.get("query", "")

            if not query:
                await websocket.send_json({"event": "error", "agent": None, "data": "Empty query"})
                continue

            await _run_research(websocket, session, query)

    except WebSocketDisconnect:
        pass
    except Exception as e:
        try:
            await websocket.send_json({"event": "error", "agent": None, "data": str(e)})
        except Exception:
            pass


async def _run_research(websocket: WebSocket, session: Session, query: str) -> None:
    """Execute the research graph and stream events to the client."""
    session_id = session.session_id
    run_id = uuid.uuid4().hex[:12]

    async def emit(payload: dict[str, Any]) -> None:
        await websocket.send_json(payload)

    try:
        # Build (or reuse) the session workspace before entering the graph
        get_workspace(session_id, _session_files(session))
    except Exception as e:
        await websocket.send_json({
            "event": "error",
            "agent": None,
            "data": {"message": f"数据加载失败：{e}"},
        })
        return

    try:
        config = _run_config(session_id, run_id, emit)
        final_state = await research_graph.ainvoke(
            _initial_state(session_id, query, run_id),
            config,
        )

        while final_state.get("__interrupt__"):
            raw_decision = await websocket.receive_text()
            decision_message = json.loads(raw_decision)
            if decision_message.get("type") != "approval":
                await websocket.send_json({
                    "event": "error",
                    "agent": "HumanReview",
                    "data": {"message": "等待审批时收到无效消息"},
                })
                continue
            decision = {
                "approved": bool(decision_message.get("approved")),
            }
            if isinstance(decision_message.get("code"), str):
                decision["code"] = decision_message["code"]
            final_state = await research_graph.ainvoke(
                Command(resume=decision),
                config,
            )

        await websocket.send_json({"event": "done", "agent": None, "data": None})
        store.add_history(session_id, {
            "query": query,
            "status": "completed",
            "steps": len(final_state.get("step_results", [])),
            "run_id": run_id,
        })
        store.update_state(session_id, {
            "last_run": {
                "run_id": run_id,
                "query": query,
                "plan": final_state.get("plan", []),
                "step_results": final_state.get("step_results", []),
                "evidence": final_state.get("evidence", []),
                "report": final_state.get("report"),
            }
        })

    except Exception as e:
        tb = traceback.format_exc()
        await websocket.send_json({
            "event": "error",
            "agent": None,
            "data": {"message": str(e), "traceback": tb},
        })
        store.add_history(session_id, {"query": query, "status": "error", "error": str(e)})


# ----- REST fallback for non-WebSocket clients -----

@router.post("/analyze", response_model=AnalysisResult)
async def analyze_sync(session_id: str, query: str):
    """Synchronous research endpoint (no streaming, for testing)."""
    session = store.get(session_id)
    if not session or not _session_files(session):
        raise HTTPException(status_code=404, detail="Session not found")

    try:
        get_workspace(session_id, _session_files(session))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"数据加载失败：{exc}") from exc

    run_id = uuid.uuid4().hex[:12]
    config = _run_config(session_id, run_id)
    final_state = await research_graph.ainvoke(
        _initial_state(session_id, query, run_id),
        config,
    )
    # The synchronous endpoint has no approval channel. Safely reject generated
    # Python steps and let the graph continue with the remaining evidence.
    while final_state.get("__interrupt__"):
        final_state = await research_graph.ainvoke(
            Command(resume={"approved": False}),
            config,
        )

    store.add_history(session_id, {"query": query, "status": "completed"})

    return AnalysisResult(
        session_id=session_id,
        query=query,
        plan=[dict(s) for s in final_state.get("plan", [])],
        step_results=[dict(r) for r in final_state.get("step_results", [])],
        evidence=final_state.get("evidence", []),
        chart_specs=final_state.get("chart_specs", []),
        report=final_state.get("report"),
        error=final_state.get("error"),
    )
