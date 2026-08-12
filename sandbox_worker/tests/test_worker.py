from pathlib import Path

from fastapi.testclient import TestClient

import sandbox_worker.app as worker


def _client(tmp_path: Path, monkeypatch) -> TestClient:
    inputs = tmp_path / "inputs"
    artifacts = tmp_path / "artifacts"
    inputs.mkdir()
    artifacts.mkdir()
    monkeypatch.setattr(worker, "INPUT_ROOT", inputs.resolve())
    monkeypatch.setattr(worker, "ARTIFACT_ROOT", artifacts.resolve())
    monkeypatch.setattr(worker, "SANDBOX_TOKEN", "test-token")
    # macOS test runners can already exceed the Linux container rlimits.
    # The production worker applies them inside its dedicated Linux container.
    monkeypatch.setattr(worker, "_limits", lambda *_: (lambda: None))
    return TestClient(worker.app)


def test_executes_code_and_collects_artifact(tmp_path: Path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    response = client.post(
        "/execute",
        headers={"X-Sandbox-Token": "test-token"},
        json={
            "session_id": "session_1",
            "code": (
                "import json\n"
                "values = INPUTS['step_1']['values']\n"
                "result = {'mean': sum(values) / len(values)}\n"
                "(OUTPUT_DIR / 'result.json').write_text(json.dumps(result))\n"
                "print(result['mean'])\n"
            ),
            "inputs": {"step_1": {"values": [1, 2, 3]}},
            "timeout_seconds": 10,
            "memory_mb": 768,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "completed"
    assert body["stdout"].strip() == "2.0"
    assert body["artifacts"][0]["name"] == "result.json"


def test_rejects_dangerous_import(tmp_path: Path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    response = client.post(
        "/execute",
        headers={"X-Sandbox-Token": "test-token"},
        json={
            "session_id": "session_1",
            "code": "import subprocess\nsubprocess.run(['id'])",
        },
    )
    assert response.status_code == 400
    assert "Blocked import" in response.json()["detail"]


def test_requires_token(tmp_path: Path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    response = client.post(
        "/execute",
        json={"session_id": "session_1", "code": "print('no')"},
    )
    assert response.status_code == 401
