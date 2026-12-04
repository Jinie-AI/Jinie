"""Module 09b: one-click native builds and store submission through Expo Application Services (EAS).

Targets
  apk          free: EAS builds an installable Android APK (download link + QR code)
  play_store   EAS builds an Android App Bundle and submits it to Google Play (internal track, draft)
  app_store    EAS builds an iOS app and submits it to App Store Connect / TestFlight

Each signed-in user connects their own Expo account (access token) and, for store submission, their own
Google Play service-account key / App Store Connect API key. These are stored server-side per user and are
never returned by the API. Without a personal token the backend machine's `eas login` session is used.
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time

from modules.logger.events import log, now
from modules.utilities import store

EAS_VERSION = "eas-cli@27"
TARGETS = {
    "apk": {"platform": "android", "profile": "preview", "submit": False, "label": "Android APK"},
    "play_store": {"platform": "android", "profile": "production", "submit": True, "label": "Google Play"},
    "app_store": {"platform": "ios", "profile": "production", "submit": True, "label": "App Store"},
}
POLL_SECONDS = 20
MAX_WAIT_SECONDS = 180 * 60  # free EAS builds can queue for over an hour
FINAL = {"FINISHED", "ERRORED", "CANCELED"}
_STATUS_CACHE = {}


def _owner_key(owner):
    return re.sub(r"[^A-Za-z0-9_-]", "_", owner or "local")[:80]


def secrets_dir(owner):
    path = store.DATA / "store_secrets" / _owner_key(owner)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _json(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _env(owner, workdir=None):
    env = {**os.environ, "EAS_NO_VCS": "1", "CI": "1", "EXPO_NO_TELEMETRY": "1"}
    if workdir:
        env["EAS_PROJECT_ROOT"] = str(workdir)
    secrets = secrets_dir(owner)
    token = (secrets / "expo-token").read_text(encoding="utf-8").strip() if (secrets / "expo-token").exists() else ""
    if token:
        env["EXPO_TOKEN"] = token
    apple = _json(secrets / "apple.json")
    if apple and (secrets / "apple-api-key.p8").exists():
        env.update(EXPO_ASC_API_KEY_PATH=str(secrets / "apple-api-key.p8"), EXPO_ASC_KEY_ID=apple["key_id"],
                   EXPO_ASC_ISSUER_ID=apple["issuer_id"], EXPO_APPLE_TEAM_ID=apple["team_id"],
                   EXPO_APPLE_TEAM_TYPE=apple.get("team_type", "INDIVIDUAL"))
    return env


def eas_command():
    found = shutil.which("eas")
    if found:
        return [found]
    npx = shutil.which("npx")
    return [npx, "-y", EAS_VERSION] if npx else None


def _run(args, owner, workdir, timeout=600):
    command = eas_command()
    if not command:
        raise RuntimeError("Node.js (npx) is required on the backend for app store builds.")
    return subprocess.run(command + args, cwd=workdir, env=_env(owner, workdir), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def account_status(owner, refresh=False):
    """Expo login and uploaded store keys for this user. Cached briefly; `eas whoami` is slow."""
    cached = _STATUS_CACHE.get(owner)
    if not refresh and cached and time.time() - cached[0] < 60:
        return cached[1]
    secrets = secrets_dir(owner)
    account, error = None, None
    if not eas_command():
        error = "Node.js is not installed on the backend."
    else:
        try:
            result = _run(["whoami"], owner, store.DATA, timeout=120)
            names = re.findall(r"^\W*([A-Za-z0-9_.-]+)(?:\s+\(Role|\s*$)", result.stdout, re.M)
            if result.returncode == 0 and names:
                account = names[0]
            else:
                error = "Expo account not connected. Add an Expo access token (expo.dev → Account settings → Access tokens)."
        except (subprocess.TimeoutExpired, OSError) as exc:
            error = f"Could not run eas-cli: {type(exc).__name__}"
    value = {
        "expo_account": account,
        "personal_token": (secrets / "expo-token").exists(),
        "error": error,
        "google_key": (secrets / "google-service-account.json").exists(),
        "apple_key": (secrets / "apple-api-key.p8").exists() and bool(_json(secrets / "apple.json")),
    }
    _STATUS_CACHE[owner] = (time.time(), value)
    return value


def save_expo_token(owner, token):
    token = token.strip()
    if not re.fullmatch(r"[A-Za-z0-9_\-]{20,200}", token):
        raise ValueError("That does not look like an Expo access token.")
    path = secrets_dir(owner) / "expo-token"
    previous = path.read_text(encoding="utf-8") if path.exists() else None
    path.write_text(token, encoding="utf-8")
    status = account_status(owner, refresh=True)
    if not status["expo_account"]:
        if previous is None:
            path.unlink()
        else:
            path.write_text(previous, encoding="utf-8")
        _STATUS_CACHE.pop(owner, None)
        raise ValueError("Expo rejected this token.")
    return status


def save_google_key(owner, content: bytes):
    data = json.loads(content.decode("utf-8"))
    if data.get("type") != "service_account" or "private_key" not in data or "client_email" not in data:
        raise ValueError("This is not a Google Cloud service-account JSON key.")
    (secrets_dir(owner) / "google-service-account.json").write_bytes(content)
    _STATUS_CACHE.pop(owner, None)
    return data["client_email"]


def save_apple_key(owner, content: bytes, key_id: str, issuer_id: str, team_id: str, team_type: str = "INDIVIDUAL"):
    text = content.decode("utf-8")
    if "BEGIN PRIVATE KEY" not in text:
        raise ValueError("Upload the AuthKey_XXXX.p8 file from App Store Connect.")
    if not re.fullmatch(r"[A-Z0-9]{10}", key_id) or not re.fullmatch(r"[A-Z0-9]{10}", team_id) or \
            not re.fullmatch(r"[0-9a-fA-F-]{36}", issuer_id):
        raise ValueError("Key ID and Team ID are 10 characters; Issuer ID is a UUID.")
    if team_type not in {"INDIVIDUAL", "COMPANY_OR_ORGANIZATION", "IN_HOUSE"}:
        raise ValueError("Unknown Apple team type.")
    secrets = secrets_dir(owner)
    (secrets / "apple-api-key.p8").write_text(text, encoding="utf-8")
    (secrets / "apple.json").write_text(json.dumps(
        {"key_id": key_id, "issuer_id": issuer_id, "team_id": team_id, "team_type": team_type}), encoding="utf-8")
    _STATUS_CACHE.pop(owner, None)


def eas_config(owner):
    secrets = secrets_dir(owner)
    submit = {}
    if (secrets / "google-service-account.json").exists():
        submit["android"] = {"serviceAccountKeyPath": "./google-service-account.json", "track": "internal",
                             "releaseStatus": "draft"}
    apple = _json(secrets / "apple.json")
    if apple:
        submit["ios"] = {"ascApiKeyPath": "./apple-api-key.p8", "ascApiKeyId": apple["key_id"],
                         "ascApiKeyIssuerId": apple["issuer_id"], "appleTeamId": apple["team_id"]}
    return {
        "cli": {"version": ">= 16.0.0", "appVersionSource": "remote"},
        "build": {
            "preview": {"distribution": "internal", "android": {"buildType": "apk"}},
            "production": {"autoIncrement": True, "android": {"buildType": "app-bundle"}},
        },
        "submit": {"production": submit},
    }


def prepare_workdir(p):
    """Copy of the exported app (no Studio-only files) plus eas.json and this user's store keys."""
    owner = p.get("owner_id")
    source = store.folder(p["id"]) / "source"
    workdir = store.folder(p["id"]) / "store-build"
    shutil.rmtree(workdir, ignore_errors=True)
    shutil.copytree(source, workdir, ignore=shutil.ignore_patterns(
        "preview.jsx", "model-candidates", "traceability.json", "test-results.json", "node_modules"))
    (workdir / "eas.json").write_text(json.dumps(eas_config(owner), indent=2), encoding="utf-8")
    for name in ("google-service-account.json", "apple-api-key.p8"):
        if (secrets_dir(owner) / name).exists():
            shutil.copy(secrets_dir(owner) / name, workdir / name)
    (workdir / ".easignore").write_text("node_modules\n.expo\n", encoding="utf-8")
    project_id = (p.get("store") or {}).get("project_id")
    if project_id:  # reuse the EAS project created by an earlier build of this app
        app = json.loads((workdir / "app.json").read_text(encoding="utf-8"))
        app["expo"].setdefault("extra", {}).setdefault("eas", {})["projectId"] = project_id
        (workdir / "app.json").write_text(json.dumps(app, indent=2), encoding="utf-8")
    return workdir


def check_target(target, status):
    if target not in TARGETS:
        raise ValueError("Unknown target.")
    if not status["expo_account"]:
        raise ValueError(status["error"] or "Expo account not connected.")
    if target == "play_store" and not status["google_key"]:
        raise ValueError("Upload a Google Play service-account key first (one-time setup).")
    if target == "app_store" and not status["apple_key"]:
        raise ValueError("Upload an App Store Connect API key first (needs an Apple Developer account).")


def _update(pid, **changes):
    with store.LOCK:
        p = store.get(pid)
        p.setdefault("store", {}).update(changes)
        store.save(p)
        return p


def _event(pid, message, stage="store"):
    with store.LOCK:
        log(store.get(pid), stage, message)


def qr_data_uri(url):
    if not url:
        return None
    import segno

    return segno.make(url, error="m").svg_data_uri(scale=5, border=2)


def _last_json(text):
    for start in [m.start() for m in re.finditer(r"^[\[{]", text, re.M)][::-1]:
        try:
            return json.loads(text[start:])
        except ValueError:
            continue
    return None


def _finish(pid, target, info):
    """Save a final EAS state together with its results (artifact link and QR code, or the error)."""
    spec, status = TARGETS[target], info["status"]
    artifacts = info.get("artifacts") or {}
    if status == "FINISHED":
        url = artifacts.get("buildUrl") or artifacts.get("applicationArchiveUrl")
        _update(pid, status=status, artifact_url=url, finished_at=now(), submitted=spec["submit"], error=None,
                qr=qr_data_uri(url if target == "apk" else store.get(pid)["store"].get("build_page")))
        _event(pid, f"{spec['label']}: build finished." + (
            " Store submission started; follow it on expo.dev and in the store console."
            if spec["submit"] else " Download it or scan the QR code on an Android phone to install."))
    else:
        _update(pid, status=status, error=(info.get("error") or {}).get("message") or "Build failed on EAS.")
        _event(pid, f"{spec['label']}: build {status.lower()}. Open the build page for the logs.", "error")


def refresh(p):
    """Ask EAS for the latest state of this app's build (after a timeout or a server restart)."""
    current = p.get("store") or {}
    if not current.get("build_id") or current.get("status") in FINAL:
        return current
    workdir = store.folder(p["id"]) / "store-build"
    viewed = _run(["build:view", current["build_id"], "--json"], p.get("owner_id"),
                  workdir if workdir.exists() else store.DATA, timeout=120)
    info = _last_json(viewed.stdout) or {}
    if info.get("status") in FINAL:
        _finish(p["id"], current.get("target", "apk"), info)
    elif info.get("status"):
        _update(p["id"], status=info["status"], error=None)
    return store.get(p["id"]).get("store") or {}


def run_store_build(pid, target, account, owner):
    spec = TARGETS[target]
    try:
        p = store.get(pid)
        workdir = prepare_workdir(p)
        _event(pid, f"{spec['label']}: preparing the exported project for Expo Application Services.")
        installed = subprocess.run([shutil.which("npm"), "ci", "--no-audit", "--no-fund", "--ignore-scripts"],
                                   cwd=workdir, capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", timeout=900)
        if installed.returncode:
            raise RuntimeError("npm ci failed: " + installed.stderr[-800:])
        if not (p.get("store") or {}).get("project_id"):
            _event(pid, f"{spec['label']}: creating the project on Expo account '{account}'.")
            init = _run(["init", "--account", account, "--non-interactive", "--force"], owner, workdir, timeout=300)
            if init.returncode:
                raise RuntimeError("eas init failed: " + (init.stderr or init.stdout)[-800:])
            app = json.loads((workdir / "app.json").read_text(encoding="utf-8"))
            project_id = ((app["expo"].get("extra") or {}).get("eas") or {}).get("projectId")
            if not project_id:
                raise RuntimeError("eas init did not return a project ID.")
            _update(pid, project_id=project_id, account=account)
        args = ["build", "--platform", spec["platform"], "--profile", spec["profile"], "--non-interactive",
                "--no-wait", "--json"]
        if spec["submit"]:
            args.append("--auto-submit")
        _event(pid, f"{spec['label']}: uploading the project and queueing the cloud build.")
        started = _run(args, owner, workdir, timeout=900)
        builds = _last_json(started.stdout)
        if started.returncode or not builds:
            raise RuntimeError("eas build failed: " + (started.stderr or started.stdout)[-1200:])
        build = builds[0] if isinstance(builds, list) else builds
        build_id = build["id"]
        slug = (build.get("project") or {}).get("slug") or store.get(pid)["store"].get("slug", "")
        _update(pid, build_id=build_id, status="IN_QUEUE",
                build_page=f"https://expo.dev/accounts/{account}/projects/{slug}/builds/{build_id}")
        _event(pid, f"{spec['label']}: build {build_id[:8]} queued on Expo. Free builds may wait in a queue first.")
        deadline, status = time.time() + MAX_WAIT_SECONDS, "IN_QUEUE"
        while time.time() < deadline:
            time.sleep(POLL_SECONDS)
            viewed = _run(["build:view", build_id, "--json"], owner, workdir, timeout=120)
            info = _last_json(viewed.stdout) or {}
            if (info.get("status") or status) != status:
                status = info["status"]
                if status not in FINAL:  # final states are saved together with their results below
                    _update(pid, status=status)
                    _event(pid, f"{spec['label']}: build {status.replace('_', ' ').lower()}.")
            if status in FINAL:
                _finish(pid, target, info)
                return
        _update(pid, status="TIMEOUT", error="Still queued or building on Expo. Use “Check again” later or open the build page.")
    except Exception as exc:  # recorded on the project; the Studio shows it
        _update(pid, status="FAILED", error=str(exc)[-1500:])
        _event(pid, f"{spec['label']} failed: {str(exc)[-600:]}", "error")


def start(p, target):
    owner = p.get("owner_id")
    status = account_status(owner)
    check_target(target, status)
    slug = json.loads((store.folder(p["id"]) / "source/app.json").read_text(encoding="utf-8"))["expo"]["slug"]
    p["store"] = {**(p.get("store") or {}), "target": target, "status": "PREPARING", "error": None,
                  "artifact_url": None, "build_id": None, "build_page": None, "started_at": now(),
                  "slug": slug, "revision": p["revision"]}
    log(p, "store", f"{TARGETS[target]['label']} build requested.")
    threading.Thread(target=run_store_build, args=(p["id"], target, status["expo_account"], owner),
                     daemon=True).start()
    return p
