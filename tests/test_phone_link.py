"""Same-Wi-Fi phone QR: only finished app builds are reachable, nothing else of Jinie."""
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import test_studio  # noqa: F401  (puts backend/ on the import path)
from modules.deployment_manager import phone_link

PID = "a" * 32


@pytest.fixture
def built(tmp_path, monkeypatch):
    build = tmp_path / PID / "preview-x"
    build.mkdir(parents=True)
    (build / "index.html").write_text("<p>Paws</p>", encoding="utf-8")
    (build / "app.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / PID / "secret.txt").write_text("source", encoding="utf-8")
    projects = {PID: {"build_revision": 1, "preview_directory": "preview-x"}}

    def get(pid):
        if pid not in projects:
            raise KeyError(pid)
        return projects[pid]

    monkeypatch.setattr(phone_link.store, "get", get)
    monkeypatch.setattr(phone_link.store, "folder", lambda pid: tmp_path / pid)
    server = ThreadingHTTPServer(("127.0.0.1", 0), phone_link._Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", projects
    server.shutdown()


def fetch(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status, r.read().decode(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, "", e.headers


def test_serves_only_the_finished_build(built):
    base, projects = built
    status, body, headers = fetch(f"{base}/a/{PID}/")
    assert status == 200 and "Paws" in body and "connect-src 'none'" in headers["Content-Security-Policy"]
    assert fetch(f"{base}/a/{PID}/app.js")[0] == 200
    assert fetch(f"{base}/a/{PID}")[1] == body  # redirect to the trailing-slash form
    for blocked in (f"/a/{PID}/../secret.txt", f"/a/{PID}/%2e%2e/secret.txt", f"/a/{'b' * 32}/", "/api/projects",
                    f"/a/{PID[:-1]}/", "/"):
        assert fetch(base + blocked)[0] == 404, blocked
    projects[PID]["build_revision"] = None  # unbuilt apps are not served
    assert fetch(f"{base}/a/{PID}/")[0] == 404


def test_link_needs_running_server_and_a_build(built, monkeypatch):
    monkeypatch.setattr(phone_link, "_server", object())
    monkeypatch.setenv("JINIE_PHONE_HOST", "192.168.1.20")
    found = phone_link.link(PID)
    assert found["url"] == f"http://192.168.1.20:{phone_link.port()}/a/{PID}/"
    assert found["qr"].startswith("data:image/svg+xml")
    assert phone_link.link("b" * 32) is None
    monkeypatch.setattr(phone_link, "_server", None)
    assert phone_link.link(PID) is None
