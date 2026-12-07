"""Makes a generated app's web build installable on a phone ("Add to Home Screen").

Writes a web app manifest, home-screen icons in the app's brand colour, a small offline service worker and the
matching <head> tags, so the hosted build opens full screen with its own name and icon on Android and iPhone.
"""
import json
import re
from html import escape

from PIL import Image, ImageDraw, ImageFont

ICONS = {"icon-192.png": 192, "icon-512.png": 512, "apple-touch-icon.png": 180}

# Network first, cached copy when offline. Only same-origin files are cached (product photos stay on their hosts).
SERVICE_WORKER = """const CACHE = "jinie-app-v1";
const SHELL = ["./", "./index.html", "./app.js", "./manifest.webmanifest", "./icon-192.png", "./icon-512.png"];
self.addEventListener("install", e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())); });
self.addEventListener("activate", e => { e.waitUntil(self.clients.claim()); });
self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  e.respondWith(fetch(e.request).then(r => { const copy = r.clone(); caches.open(CACHE).then(c => c.put(e.request, copy)); return r; })
    .catch(() => caches.match(e.request).then(r => r || caches.match("./index.html"))));
});
"""

# Registered only on the hosted site, never inside Jinie's sandboxed preview frame.
REGISTER = ('<script>if("serviceWorker" in navigator&&location.protocol==="https:"&&window.self===window.top)'
            '{window.addEventListener("load",function(){navigator.serviceWorker.register("./sw.js").catch(function(){});});}</script>')


def _colour(value, fallback):
    return value if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value) else fallback


def _font(size):
    for name in ("arialbd.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf", "segoeuib.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def icon(name, colour, size):
    """Square icon: the app's initial in white on its brand colour (phones apply their own rounded mask)."""
    image = Image.new("RGB", (size, size), colour)
    draw = ImageDraw.Draw(image)
    letter = (re.sub(r"[^A-Za-z0-9]", "", name)[:1] or "J").upper()
    font = _font(int(size * 0.5))
    box = draw.textbbox((0, 0), letter, font=font)
    draw.text(((size - (box[2] - box[0])) / 2 - box[0], (size - (box[3] - box[1])) / 2 - box[1]), letter,
              fill="#ffffff", font=font)
    return image


def add_install_support(out_dir, config):
    name = str(config.get("name") or "My App").strip()[:45] or "My App"
    primary = _colour(config.get("primary"), "#6d28d9")
    background = _colour(config.get("secondary"), "#ffffff")
    for file, size in ICONS.items():
        icon(name, primary, size).save(out_dir / file, "PNG")
    manifest = {
        "name": name,
        "short_name": name[:12],
        "description": f"{name}, made with Jinie.",
        "start_url": "./",
        "scope": "./",
        "display": "standalone",
        "orientation": "portrait",
        "theme_color": primary,
        "background_color": background,
        "icons": [
            {"src": "icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
            {"src": "icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
        ],
    }
    (out_dir / "manifest.webmanifest").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "sw.js").write_text(SERVICE_WORKER, encoding="utf-8")
    title = escape(name)
    head = (f'<title>{title}</title><meta name="theme-color" content="{primary}">'
            '<link rel="manifest" href="./manifest.webmanifest">'
            '<link rel="icon" type="image/png" href="./icon-192.png">'
            '<link rel="apple-touch-icon" href="./apple-touch-icon.png">'
            '<meta name="mobile-web-app-capable" content="yes">'
            '<meta name="apple-mobile-web-app-capable" content="yes">'
            f'<meta name="apple-mobile-web-app-title" content="{escape(name[:12])}">'
            '<meta name="apple-mobile-web-app-status-bar-style" content="default">')
    index = out_dir / "index.html"
    html = index.read_text(encoding="utf-8")
    html = re.sub(r"<title>.*?</title>", lambda _: head, html, count=1)
    html = html.replace("</body>", REGISTER + "</body>", 1)
    index.write_text(html, encoding="utf-8")
    return manifest
