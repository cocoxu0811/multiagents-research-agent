"""Client for the isolated Python sandbox worker."""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.config import get_settings
from app.services.workspace_service import Workspace


class SandboxUnavailableError(RuntimeError):
    pass


def _structured_inputs(
    input_from: int | list[int] | None,
    artifacts: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    if input_from is None:
        return {}
    step_ids = input_from if isinstance(input_from, list) else [input_from]
    inputs: dict[str, Any] = {}
    for step_id in step_ids:
        artifact = artifacts.get(f"step_{step_id}")
        if artifact is None:
            raise ValueError(f"No artifact found for step {step_id}")
        inputs[f"step_{step_id}"] = artifact
    raw = json.dumps(inputs, ensure_ascii=False, default=str)
    if len(raw.encode("utf-8")) > 5 * 1024 * 1024:
        raise ValueError("Sandbox structured inputs exceed 5 MB")
    return inputs


def run_python(
    workspace: Workspace,
    args: dict[str, Any],
    artifacts: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Execute Python through the external worker; never in the API process."""
    code = str(args.get("code", "")).strip()
    if not code:
        raise ValueError("Missing required arg 'code'")

    settings = get_settings()
    payload = {
        "session_id": workspace.session_id,
        "code": code,
        "input_files": [f.file_path.rsplit("/", 1)[-1] for f in workspace.files],
        "inputs": _structured_inputs(args.get("input_from"), artifacts),
        "timeout_seconds": min(
            int(args.get("timeout_seconds", settings.sandbox_timeout_seconds)),
            settings.sandbox_timeout_seconds,
        ),
        "memory_mb": settings.sandbox_memory_mb,
    }
    try:
        response = httpx.post(
            f"{settings.sandbox_url.rstrip('/')}/execute",
            json=payload,
            headers={"X-Sandbox-Token": settings.sandbox_token},
            timeout=settings.sandbox_timeout_seconds + 10,
        )
    except httpx.HTTPError as exc:
        raise SandboxUnavailableError(
            "Python sandbox is unavailable. Start the sandbox-worker service."
        ) from exc

    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        raise ValueError(f"Sandbox rejected execution: {detail}")

    result = response.json()
    if result.get("status") != "completed":
        message = result.get("stderr") or f"Sandbox status: {result.get('status')}"
        raise RuntimeError(message[-2000:])
    return result
