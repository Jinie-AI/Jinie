"""Instant phone QR: every built app can be opened on a phone on the same Wi-Fi, with no account or setup.

A small read-only server on the local network serves only finished app builds at
http://<this computer's LAN address>:<JINIE_PHONE_PORT>/a/<project id>/ — nothing else of Jinie (no API, no source,
no other files) is reachable from the network. Project ids are 32 random hex characters, so a link cannot be guessed.
Set JINIE_PHONE_LINK=0 to turn it off. For a link that works anywhere, publish to Firebase Hosting instead.
"""
import logging
import os
import re
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from modules.deployment_manager.store_deploy import qr_data_uri
from modules.utilities import store

LOGGER = logging.getLogger(__name__)
TYPES = {".html": "text/html; charset=utf-8", ".js": "application/javascript", ".css": "text/css",
         ".png": "image/png", ".webmanifest": "application/manifest+json", ".json": "application/json"}
CSP = ("default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data: https:; "
       "manifest-src 'self'; connect-src 'none'; font-src data:;")
_server = None


def port():
    return int(os.getenv("JINIE_PHONE_PORT", "8765"))


def lan_ip():
    """The address other devices on this network use to reach this computer (no packets are sent)."""
    override = os.getenv("JINIE_PHONE_HOST", "").strip()
    if override:
        return override
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
    except OSError:
        return None
    return None if ip.startswith("127.") else ip


def build_file(pid, asset):
    """Path of a file in a project's finished build, or None. Only built apps are ever served."""
    if not re.fullmatch(r"[0-9a-f]{32}", pid or ""):
        return None
    try:
        p = store.get(pid)
    except KeyError:
        return None
    if p.get("build_revision") is None or not p.get("preview_directory"):
        return None
    base = (store.folder(pid) / p["preview_directory"]).resolve()
    path = (base / (asset or "index.html")).resolve()
    return path if path.is_relative_to(base) and path.is_file() else None


class _Handler(BaseHTTPRequestHandler):
    server_version = "JiniePhone"
    sys_version = ""

    def do_GET(self):
        match = re.fullmatch(r"/a/([0-9a-f]{32})(?:/(.*))?", self.path.split("?", 1)[0])
        if match and match.group(2) is None:  # /a/<id> -> /a/<id>/ so relative asset links resolve
            self.send_response(301)
            self.send_header("Location", f"/a/{match.group(1)}/")
            self.end_headers()
            return
        path = build_file(match.group(1), match.group(2)) if match else None
        if not path:
            self.send_error(404, "App not found. Build it in Jinie first.")
            return
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", TYPES.get(path.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_args):  # keep the backend log quiet
        pass


def start():
    """Start the phone server once; failures (port taken, no network) only disable the phone QR."""
    global _server
    if _server or os.getenv("JINIE_PHONE_LINK", "1") == "0":
        return
    try:
        _server = ThreadingHTTPServer(("0.0.0.0", port()), _Handler)
    except OSError as exc:
        LOGGER.warning("Phone QR server unavailable on port %s: %s", port(), exc)
        return
    threading.Thread(target=_server.serve_forever, name="jinie-phone-link", daemon=True).start()
    LOGGER.info("Phone QR server on port %s (same Wi-Fi as this computer)", port())


def link(pid):
    """{url, qr} for opening a built app on a phone on the same Wi-Fi, or None when unavailable."""
    ip = lan_ip()
    if not _server or not ip or not build_file(pid, "index.html"):
        return None
    url = f"http://{ip}:{port()}/a/{pid}/"
    return {"url": url, "qr": qr_data_uri(url), "network": "same Wi-Fi"}
