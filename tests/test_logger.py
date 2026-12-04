"""Application logging: request ids, JSON log file, project events with levels, secret redaction."""
import json
import logging

from test_studio import approve, client, isolated_project_runtime, new, wait  # noqa: F401


def log_lines():
    from pathlib import Path
    handlers = logging.getLogger("jinie").handlers
    for handler in handlers:
        handler.flush()
    path = Path(next(h.baseFilename for h in handlers if hasattr(h, "baseFilename")))
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_requests_get_ids_and_are_logged():
    response = client.get("/api/projects", headers={"X-Request-ID": "test-req-123"})
    assert response.headers["X-Request-ID"] == "test-req-123"
    entry = next(e for e in reversed(log_lines()) if e.get("request_id") == "test-req-123" and e["logger"] == "jinie.http")
    assert entry["status"] == 200 and entry["method"] == "GET" and "duration_ms" in entry
    assert client.get("/api/projects/" + "0" * 32).headers["X-Request-ID"]


def test_project_events_have_levels_and_reach_the_log_file():
    p = approve(new())
    client.post(f"/api/projects/{p['id']}/build")
    built = wait(p["id"])
    assert all("level" in e for e in built["events"][-3:])
    assert any(e.get("project_id") == p["id"] and e.get("stage") == "ready" for e in log_lines())
    text = client.get(f"/api/projects/{p['id']}/logs")
    assert text.status_code == 200 and "INFO" in text.text and "ready" in text.text


def test_secrets_are_redacted():
    from modules.logger.setup import redact
    assert "sk-abcdefghijklmnop" not in redact("key sk-abcdefghijklmnopqrstu used")
    assert "hunter22secret" not in redact('password="hunter22secret"')
    assert "eyJhbGciOi" not in redact("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload")
