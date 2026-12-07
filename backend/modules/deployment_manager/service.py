"""Module 09: publish an app's web build to Firebase Hosting so it can be opened and installed on any phone.

Every generated app gets its own Hosting site in the configured Firebase project (https://<app>-<id>.web.app),
so apps never overwrite each other. The build already contains a web app manifest, icons and a service worker
(modules/compiler/web_app.py): visitors can "Add to Home Screen" and the app opens full screen like a native app.

Setup on the backend machine, once:
  npx firebase-tools login          (or set GOOGLE_APPLICATION_CREDENTIALS to a service-account key)
  JINIE_FIREBASE_PROJECT=<project>  (defaults to FIREBASE_PROJECT_ID, then jinie-web-app)
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from modules.deployment_manager.store_deploy import qr_data_uri
from modules.logger.events import log, now
from modules.utilities import store

FIREBASE_TOOLS = "firebase-tools@15"
PROJECT_PATTERN = r"[a-z][a-z0-9-]{4,28}[a-z0-9]"


def firebase_project():
    return os.getenv("JINIE_FIREBASE_PROJECT") or os.getenv("FIREBASE_PROJECT_ID") or "jinie-web-app"


def firebase_command():
    found = shutil.which("firebase")
    if found:
        return [found]
    npx = shutil.which("npx")
    return [npx, "-y", FIREBASE_TOOLS] if npx else None


def signed_in():
    """Firebase CLI login (stored by `firebase login`) or a service-account key."""
    key = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "")
    if key and Path(key).is_file():
        return True
    config = Path.home() / ".config/configstore/firebase-tools.json"
    try:
        data = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return bool((data.get("tokens") or {}).get("refresh_token") or data.get("user"))


def web_status():
    project = firebase_project()
    ready = bool(firebase_command()) and signed_in() and bool(re.fullmatch(PROJECT_PATTERN, project))
    return {
        "ready": ready,
        "node": bool(firebase_command()),
        "signed_in": signed_in(),
        "project": project,
        "setup": None if ready else "On the computer running Jinie, run:  npx firebase-tools login  "
                                    "(sign in with the Google account that owns the Firebase project), then deploy again.",
    }


def site_id(p, pid):
    """Stable, globally unique Hosting site id for one app, e.g. sweet-crumbs-3f9a1c."""
    slug = re.sub(r"[^a-z0-9]+", "-", str(p.get("name", "")).casefold()).strip("-")[:20].strip("-")
    if not slug or not slug[0].isalpha():
        slug = ("app-" + slug).strip("-")[:20]
    return f"{slug}-{hashlib.sha256(pid.encode()).hexdigest()[:6]}"


def _parse(text):
    for start in [m.start() for m in re.finditer(r"^[\[{]", text or "", re.M)][::-1]:
        try:
            return json.loads(text[start:])
        except ValueError:
            continue
    return None


def _firebase(args, cwd, timeout=600):
    command = firebase_command()
    if not command:
        raise RuntimeError("Node.js (npx) is required on the backend to publish web apps.")
    result = subprocess.run(command + args + ["--non-interactive", "--json"], cwd=cwd, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=timeout)
    payload = _parse(result.stdout) or {}
    if result.returncode or payload.get("status") == "error":
        detail = payload.get("error") or (result.stderr or result.stdout)[-1500:]
        if re.search(r"auth|login|credentials|401|403", str(detail), re.I):
            detail = f"{detail}\n\nSign in once on this computer: npx firebase-tools login"
        raise RuntimeError(str(detail).strip())
    return payload


def _ensure_site(site, project, cwd):
    listed = _firebase(["hosting:sites:list", "--project", project], cwd, timeout=300)
    names = {str(s.get("name", "")).rsplit("/", 1)[-1] for s in (listed.get("result") or {}).get("sites", [])}
    if site not in names:
        _firebase(["hosting:sites:create", site, "--project", project], cwd, timeout=300)


def deploy_project(p, pid, project):
    try:
        base = store.folder(pid)
        site = p.get("web_site") or site_id(p, pid)
        no_cache = {"key": "Cache-Control", "value": "no-cache"}
        (base / "firebase.json").write_text(json.dumps({"hosting": {
            "site": site,
            "public": p.get("preview_directory", "preview"),
            "ignore": ["**/.*"],
            "rewrites": [{"source": "**", "destination": "/index.html"}],
            "headers": [{"source": "/@(index.html|sw.js|manifest.webmanifest)", "headers": [no_cache]}],
        }}, indent=2), encoding="utf-8")
        _ensure_site(site, project, base)
        _firebase(["deploy", "--only", "hosting", "--project", project], base)
        url = f"https://{site}.web.app"
        p["web_site"] = site
        p["deployment"] = {
            "url": url,
            "qr": qr_data_uri(url),
            "site": site,
            "time": now(),
            "revision": p["revision"],
            "build_id": pid + "-" + str(p["build_revision"]),
        }
        p["status"] = "ready"
        log(p, "deployment", f"Published to {url}. Scan the QR code on a phone and choose Add to Home Screen.")
    except Exception as e:
        p["status"] = "ready"
        p["error"] = str(e)[:2000]
        log(p, "error", "Web deployment failed: " + str(e)[:2000])  # log() saves the project
