"""One-click store deployment, with eas-cli and npm replaced by fakes (no network, no Expo account)."""
import json
import subprocess
import time
from types import SimpleNamespace

import pytest

from test_studio import approve, client, isolated_project_runtime, new, wait  # noqa: F401  (fixture reuse)


@pytest.fixture
def fake_eas(monkeypatch):
    from modules.deployment_manager import store_deploy

    calls = []
    views = iter([{"status": "IN_PROGRESS"}, {"status": "FINISHED", "artifacts": {"buildUrl": "https://expo.dev/artifacts/eas/app.apk"}}])

    def run(args, owner, workdir, timeout=600):
        calls.append(args)
        if args[0] == "whoami":
            return SimpleNamespace(returncode=0, stdout="demo-account\n", stderr="")
        if args[0] == "init":
            app = json.loads((workdir / "app.json").read_text(encoding="utf-8"))
            app["expo"]["extra"] = {"eas": {"projectId": "11111111-2222-3333-4444-555555555555"}}
            (workdir / "app.json").write_text(json.dumps(app), encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if args[0] == "build":
            return SimpleNamespace(returncode=0, stdout='[{"id": "abcdef12-0000", "project": {"slug": "test-shop"}}]', stderr="")
        if args[0] == "build:view":
            return SimpleNamespace(returncode=0, stdout=json.dumps(next(views)), stderr="")
        raise AssertionError(args)

    monkeypatch.setattr(store_deploy, "_run", run)
    monkeypatch.setattr(store_deploy, "eas_command", lambda: ["eas"])
    monkeypatch.setattr(store_deploy, "POLL_SECONDS", 0)
    real_run = subprocess.run
    monkeypatch.setattr(store_deploy.subprocess, "run",
                        lambda cmd, **kw: SimpleNamespace(returncode=0, stdout="", stderr="")
                        if "ci" in cmd else real_run(cmd, **kw))
    store_deploy._STATUS_CACHE.clear()
    return calls


def built_project():
    p = approve(new())
    assert client.post(f"/api/projects/{p['id']}/build").status_code == 200
    p = wait(p["id"])
    assert p["status"] == "ready", p.get("error")
    return p


def wait_store(pid):
    for _ in range(200):
        p = client.get("/api/projects/" + pid).json()
        if p.get("store", {}).get("status") in {"FINISHED", "FAILED", "ERRORED"}:
            return p
        time.sleep(0.05)
    pytest.fail("store build did not finish")


def test_apk_build_end_to_end(fake_eas):
    p = built_project()
    assert client.get("/api/store/status").json()["expo_account"] == "demo-account"
    r = client.post(f"/api/projects/{p['id']}/store-deploy", json={"target": "apk"})
    assert r.status_code == 200, r.text
    done = wait_store(p["id"])["store"]
    assert done["status"] == "FINISHED" and done["artifact_url"].endswith(".apk")
    assert done["qr"].startswith("data:image/svg+xml")
    assert done["project_id"] == "11111111-2222-3333-4444-555555555555"
    build_args = next(a for a in fake_eas if a[0] == "build")
    assert build_args[:5] == ["build", "--platform", "android", "--profile", "preview"] and "--auto-submit" not in build_args
    # The second build reuses the EAS project instead of creating another one.
    fake_eas.clear()
    from modules.deployment_manager import store_deploy
    workdir = store_deploy.prepare_workdir(client.get("/api/projects/" + p["id"]).json())
    assert json.loads((workdir / "app.json").read_text())["expo"]["extra"]["eas"]["projectId"].startswith("1111")
    assert not (workdir / "preview.jsx").exists() and (workdir / "eas.json").exists()


def test_store_targets_need_keys(fake_eas):
    p = built_project()
    for target, message in (("play_store", "Google Play"), ("app_store", "App Store Connect")):
        r = client.post(f"/api/projects/{p['id']}/store-deploy", json={"target": target})
        assert r.status_code == 409 and message in r.json()["detail"]


def test_google_key_enables_play_store_submission(fake_eas):
    p = built_project()
    bad = client.post("/api/store/google-key", files={"file": ("key.json", b'{"type": "user"}', "application/json")})
    assert bad.status_code == 422
    key = {"type": "service_account", "private_key": "-----BEGIN PRIVATE KEY-----\\nx\\n-----END PRIVATE KEY-----\\n",
           "client_email": "publisher@demo.iam.gserviceaccount.com"}
    ok = client.post("/api/store/google-key", files={"file": ("key.json", json.dumps(key).encode(), "application/json")})
    assert ok.status_code == 200 and ok.json()["service_account"].startswith("publisher@")
    assert "private_key" not in json.dumps(client.get("/api/store/status").json())
    r = client.post(f"/api/projects/{p['id']}/store-deploy", json={"target": "play_store"})
    assert r.status_code == 200, r.text
    wait_store(p["id"])
    build_args = next(a for a in fake_eas if a[0] == "build")
    assert "--auto-submit" in build_args and "production" in build_args
    from modules.deployment_manager import store_deploy
    config = store_deploy.eas_config(None)
    assert config["submit"]["production"]["android"]["track"] == "internal"


def test_store_deploy_requires_current_build(fake_eas):
    p = new()
    r = client.post(f"/api/projects/{p['id']}/store-deploy", json={"target": "apk"})
    assert r.status_code == 409
