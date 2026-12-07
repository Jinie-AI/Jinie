"""Install on a phone: installable web build (manifest, icons, service worker) and per-app Firebase Hosting sites."""
import json
import re
import time

from PIL import Image

from test_studio import approve, client, isolated_project_runtime, new, wait  # noqa: F401


def test_web_build_is_installable(tmp_path):
    from modules.compiler.web_app import add_install_support

    (tmp_path / "index.html").write_text("<html><head><title>Jinie app preview</title></head><body></body></html>",
                                         encoding="utf-8")
    add_install_support(tmp_path, {"name": "Sweet Crumbs <Bakery>", "primary": "#e8467c", "secondary": "#fff0f5"})
    manifest = json.loads((tmp_path / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert manifest["name"] == "Sweet Crumbs <Bakery>" and manifest["display"] == "standalone"
    assert manifest["theme_color"] == "#e8467c"
    for name, size in {"icon-192.png": 192, "icon-512.png": 512, "apple-touch-icon.png": 180}.items():
        assert Image.open(tmp_path / name).size == (size, size)
    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "<title>Sweet Crumbs &lt;Bakery&gt;</title>" in html and 'rel="manifest"' in html
    assert "apple-touch-icon" in html and "serviceWorker" in html and (tmp_path / "sw.js").is_file()


def test_every_app_gets_its_own_site():
    from modules.deployment_manager.service import site_id

    a, b = site_id({"name": "Sweet Crumbs"}, "p1"), site_id({"name": "Sweet Crumbs"}, "p2")
    assert a != b and a.startswith("sweet-crumbs-") and a == site_id({"name": "Sweet Crumbs"}, "p1")
    for name in ["Sweet Crumbs", "123 Shop", "", "Café Ünïcode!!", "A" * 80]:
        assert re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", site_id({"name": name}, "pid"))


def test_deploy_needs_setup_and_explains_it(monkeypatch):
    from modules.engine import api

    monkeypatch.setattr(api, "web_status", lambda: {"ready": False, "setup": "run npx firebase-tools login"})
    p = new()
    response = client.post(f"/api/projects/{p['id']}/deploy")
    assert response.status_code == 409 and "firebase-tools login" in response.json()["detail"]


def test_publish_returns_link_and_qr(monkeypatch):
    from modules.deployment_manager import service
    from modules.engine import api
    from modules.utilities import store

    monkeypatch.setattr(api, "web_status", lambda: {"ready": True, "project": "jinie-web-app", "setup": None})
    calls = []

    def firebase(args, cwd, timeout=600):
        calls.append(args)
        return {"status": "success", "result": {"sites": []}}

    monkeypatch.setattr(service, "_firebase", firebase)
    p = approve(new())
    assert client.post(f"/api/projects/{p['id']}/build").status_code == 200
    p = wait(p["id"])
    assert p["status"] == "ready", p.get("error")
    preview = store.folder(p["id"]) / p["preview_directory"]
    assert (preview / "manifest.webmanifest").is_file() and (preview / "icon-512.png").is_file()
    assert client.get(f"/api/projects/{p['id']}/preview/manifest.webmanifest").headers["content-type"].startswith(
        "application/manifest+json")
    assert client.post(f"/api/projects/{p['id']}/deploy").status_code == 200
    for _ in range(100):
        p = client.get("/api/projects/" + p["id"]).json()
        if p["status"] != "deploying":
            break
        time.sleep(0.05)
    site = service.site_id(p, p["id"])
    assert p["deployment"]["url"] == f"https://{site}.web.app" and p["deployment"]["qr"].startswith("data:image/svg")
    assert ["hosting:sites:create", site, "--project", "jinie-web-app"] in calls
    assert json.loads((store.folder(p["id"]) / "firebase.json").read_text())["hosting"]["site"] == site
