"""Isolated Python execution worker.

This service is intentionally separate from the main API process. The Docker
container is read-only, non-root, capability-free, resource-limited, and only
connected to an internal network. Each execution receives a fresh output
directory and a subprocess-level set of rlimits.
"""

from __future__ import annotations

import ast
import hmac
import json
import os
import re
import resource
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field


INPUT_ROOT = Path(os.getenv("SANDBOX_INPUT_ROOT", "/inputs")).resolve()
ARTIFACT_ROOT = Path(os.getenv("SANDBOX_ARTIFACT_ROOT", "/artifacts")).resolve()
SANDBOX_TOKEN = os.getenv("SANDBOX_TOKEN", "")
MAX_OUTPUT_BYTES = int(os.getenv("SANDBOX_MAX_OUTPUT_BYTES", str(32 * 1024 * 1024)))
MAX_ARTIFACTS = int(os.getenv("SANDBOX_MAX_ARTIFACTS", "20"))
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")

BLOCKED_IMPORTS = {
    "ctypes",
    "http",
    "multiprocessing",
    "os",
    "resource",
    "shutil",
    "signal",
    "socket",
    "subprocess",
    "sys",
    "urllib",
}
BLOCKED_CALLS = {"compile", "eval", "exec", "__import__"}


class ExecuteRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=80)
    code: str = Field(min_length=1, max_length=50_000)
    input_files: list[str] = Field(default_factory=list, max_length=30)
    inputs: dict[str, object] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=30, ge=1, le=120)
    memory_mb: int = Field(default=512, ge=128, le=1024)


class ArtifactInfo(BaseModel):
    name: str
    relative_path: str
    size_bytes: int
    media_type: str


class ExecuteResponse(BaseModel):
    run_id: str
    status: str
    exit_code: int | None
    duration_ms: int
    stdout: str
    stderr: str
    artifacts: list[ArtifactInfo]


app = FastAPI(title="Research Python Sandbox", docs_url=None, redoc_url=None)


def require_token(x_sandbox_token: str = Header(default="")) -> None:
    if not SANDBOX_TOKEN or not hmac.compare_digest(x_sandbox_token, SANDBOX_TOKEN):
        raise HTTPException(status_code=401, detail="Invalid sandbox token")


def _validate_code(code: str) -> None:
    """Reject obvious host/process/network escape primitives before execution."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise HTTPException(status_code=400, detail=f"Python syntax error: {exc}") from exc

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots = {alias.name.split(".", 1)[0] for alias in node.names}
            blocked = roots & BLOCKED_IMPORTS
            if blocked:
                raise HTTPException(
                    status_code=400,
                    detail=f"Blocked import: {', '.join(sorted(blocked))}",
                )
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".", 1)[0]
            if root in BLOCKED_IMPORTS:
                raise HTTPException(status_code=400, detail=f"Blocked import: {root}")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in BLOCKED_CALLS:
                raise HTTPException(status_code=400, detail=f"Blocked call: {node.func.id}")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            raise HTTPException(status_code=400, detail="Dunder attribute access is blocked")


def _safe_input_names(names: list[str]) -> list[str]:
    safe: list[str] = []
    for name in names:
        if Path(name).name != name or name in {"", ".", ".."}:
            raise HTTPException(status_code=400, detail=f"Invalid input file name: {name}")
        path = (INPUT_ROOT / name).resolve()
        if INPUT_ROOT not in path.parents or not path.is_file():
            raise HTTPException(status_code=400, detail=f"Input file not found: {name}")
        safe.append(name)
    return safe


def _limits(cpu_seconds: int, memory_mb: int):
    def apply() -> None:
        def set_limit(kind: int, soft: int, hard: int) -> None:
            try:
                resource.setrlimit(kind, (soft, hard))
            except (OSError, ValueError):
                # macOS development processes can inherit limits that cannot be
                # lowered in preexec. Docker still enforces container limits.
                pass

        memory_bytes = memory_mb * 1024 * 1024
        set_limit(resource.RLIMIT_CPU, cpu_seconds, cpu_seconds + 1)
        set_limit(resource.RLIMIT_AS, memory_bytes, memory_bytes)
        set_limit(resource.RLIMIT_FSIZE, MAX_OUTPUT_BYTES, MAX_OUTPUT_BYTES)
        set_limit(resource.RLIMIT_NOFILE, 64, 64)
        if hasattr(resource, "RLIMIT_NPROC"):
            set_limit(resource.RLIMIT_NPROC, 32, 32)

    return apply


def _media_type(path: Path) -> str:
    return {
        ".csv": "text/csv",
        ".json": "application/json",
        ".md": "text/markdown",
        ".txt": "text/plain",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".svg": "image/svg+xml",
        ".parquet": "application/vnd.apache.parquet",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }.get(path.suffix.lower(), "application/octet-stream")


def _collect_artifacts(session_id: str, run_id: str, output_dir: Path) -> list[ArtifactInfo]:
    artifacts: list[ArtifactInfo] = []
    total_size = 0
    for path in sorted(output_dir.rglob("*")):
        if not path.is_file():
            continue
        size = path.stat().st_size
        total_size += size
        if total_size > MAX_OUTPUT_BYTES:
            path.unlink(missing_ok=True)
            raise HTTPException(status_code=413, detail="Sandbox artifacts exceed size limit")
        if len(artifacts) >= MAX_ARTIFACTS:
            path.unlink(missing_ok=True)
            continue
        relative = path.relative_to(ARTIFACT_ROOT).as_posix()
        artifacts.append(
            ArtifactInfo(
                name=path.name,
                relative_path=relative,
                size_bytes=size,
                media_type=_media_type(path),
            )
        )
    return artifacts


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post(
    "/execute",
    response_model=ExecuteResponse,
    dependencies=[Depends(require_token)],
)
async def execute(request: ExecuteRequest) -> ExecuteResponse:
    if not SAFE_ID.fullmatch(request.session_id):
        raise HTTPException(status_code=400, detail="Invalid session id")

    _validate_code(request.code)
    input_names = _safe_input_names(request.input_files)
    serialized_inputs = json.dumps(request.inputs, ensure_ascii=False, default=str)
    if len(serialized_inputs.encode("utf-8")) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Structured inputs exceed 5 MB")
    run_id = uuid.uuid4().hex[:16]
    output_dir = (ARTIFACT_ROOT / request.session_id / run_id).resolve()
    if ARTIFACT_ROOT not in output_dir.parents:
        raise HTTPException(status_code=400, detail="Invalid output directory")
    output_dir.mkdir(parents=True, exist_ok=False)

    wrapper = (
        "from pathlib import Path\n"
        "import json\n"
        f"INPUT_DIR = Path({str(INPUT_ROOT)!r})\n"
        f"OUTPUT_DIR = Path({str(output_dir)!r})\n"
        f"INPUT_FILES = {input_names!r}\n"
        f"INPUTS = json.loads({serialized_inputs!r})\n"
        "# User code starts below. Write deliverables only under OUTPUT_DIR.\n"
        f"{request.code}\n"
    )

    script_path: Path | None = None
    started = time.monotonic()
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".py",
            prefix="research_",
            delete=False,
            encoding="utf-8",
        ) as script:
            script.write(wrapper)
            script_path = Path(script.name)

        process = subprocess.Popen(
            [sys.executable, "-I", str(script_path)],
            cwd=output_dir,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env={
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "PYTHONHASHSEED": "0",
                "MPLCONFIGDIR": "/tmp/matplotlib",
                "HOME": "/tmp",
            },
            preexec_fn=_limits(request.timeout_seconds, request.memory_mb),
            start_new_session=True,
        )
        try:
            stdout, stderr = process.communicate(timeout=request.timeout_seconds + 2)
            status = "completed" if process.returncode == 0 else "failed"
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            stdout, stderr = process.communicate()
            status = "timeout"
            process.returncode = None
    finally:
        if script_path is not None:
            script_path.unlink(missing_ok=True)

    duration_ms = int((time.monotonic() - started) * 1000)
    artifacts = _collect_artifacts(request.session_id, run_id, output_dir)
    return ExecuteResponse(
        run_id=run_id,
        status=status,
        exit_code=process.returncode,
        duration_ms=duration_ms,
        stdout=stdout[-20_000:],
        stderr=stderr[-20_000:],
        artifacts=artifacts,
    )
