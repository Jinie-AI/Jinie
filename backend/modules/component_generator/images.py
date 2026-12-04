"""Product photos for generated apps.

* Unsplash, when UNSPLASH_ACCESS_KEY is configured.
* Otherwise Openverse (free, no key): Creative Commons photos searched by each product's own name, with the
  photographer credit and licence saved alongside the image. Disable with JINIE_IMAGE_SEARCH=0.
Only short product names are searched, never the customer's brief. No model calls.
"""
import os
import re
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Thread
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import json
from pathlib import Path
from threading import Lock

import httpx

from modules.utilities.performance import memoized

OPENVERSE = "https://api.openverse.org/v1/images/"
_HEADERS = {"User-Agent": "JinieAppBuilder/2.0 (generated app product photos)"}
_CACHE_LOCK = Lock()


def configuration():
    return {"configured": bool(os.getenv("UNSPLASH_ACCESS_KEY", "").strip()), "provider": "Unsplash"}


def _allowed_url(url, host):
    return isinstance(url, str) and urlsplit(url).scheme == "https" and urlsplit(url).hostname == host


def _credit_url(url):
    parts = urlsplit(url)
    params = dict(parse_qsl(parts.query))
    params.update(utm_source="jinie", utm_medium="referral")
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(params), ""))


def _search(query):
    response = httpx.get(
        "https://api.unsplash.com/search/photos",
        params={"query": query, "per_page": 5, "content_filter": "high", "order_by": "relevant"},
        headers={"Authorization": "Client-ID " + os.environ["UNSPLASH_ACCESS_KEY"], "Accept-Version": "v1"},
        timeout=httpx.Timeout(2.0, connect=0.75),
    )
    response.raise_for_status()
    return response.json().get("results", [])


@memoized(maxsize=32, ttl=600)
def _search_batch(queries, credential_digest):
    # Independent searches run together. Exceptions aren't retained in the cache.
    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(zip(queries, pool.map(_search, queries)))


def _track(download_urls):
    def track(url):
        try:
            httpx.get(url, headers={"Authorization": "Client-ID " + os.environ["UNSPLASH_ACCESS_KEY"]}, timeout=1.0).raise_for_status()
        except (httpx.HTTPError, KeyError):
            pass
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(track, download_urls))


def _cache_path():
    from modules.utilities import store
    return store.DATA / "image_cache.json"


# Checked photos for every product Jinie knows (scripts/build-image-library.py); used before any live search.
LIBRARY_PATH = Path(__file__).resolve().parents[2] / "studio/image_library.json"


def _library():
    try:
        return json.loads(LIBRARY_PATH.read_text(encoding="utf-8")) if LIBRARY_PATH else {}
    except (OSError, ValueError):
        return {}


def _cache_read():
    try:
        runtime = json.loads(_cache_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        runtime = {}
    return {**_library(), **runtime}


def _cache_write(updates):
    with _CACHE_LOCK:
        try:
            data = json.loads(_cache_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data.update(updates)
        path = _cache_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


# Stock-photo collections inside Openverse: modern product photography rather than personal snapshots.
STOCK_SOURCES = "stocksnap,wordpress,rawpixel,nappy"


def _openverse_search(query):
    response = httpx.get(OPENVERSE, params={"q": query, "page_size": 20, "source": STOCK_SOURCES, "mature": "false"},
                         headers=_HEADERS, timeout=httpx.Timeout(8.0, connect=3.0))
    response.raise_for_status()
    return response.json().get("results", [])


def _image_loads(url):
    try:
        response = httpx.head(url, headers=_HEADERS, timeout=4.0, follow_redirects=True)
        return response.status_code == 200 and response.headers.get("content-type", "").startswith("image/")
    except httpx.HTTPError:
        return False


def _sized(url):
    # Flickr originals are large; the 640px rendition is plenty for a phone card and loads quickly.
    return re.sub(r"_[bhko]\.jpg$", "_z.jpg", url) if "staticflickr.com" in url else url


_AVOID = re.compile(r"(?:png|sticker|vector|illustration|illustrated|drawing|clipart|clip art|icon|logo|mockup|"
                    r"cartoon|ancient|antique|museum|painting|engraving|lithograph|etching|poster|swag|wordpress|doll|toy|figurine|"
                    r"\d{3,4}s?|century|portrait of|woman|man|girl|boy|people|person)", re.I)


_LOOSE_LAST = {"set", "box", "bunch", "pack", "plan", "size", "bar", "vase", "loaf", "bowl", "slice", "pro", "lite",
               "plus", "gb", "visit", "groom", "trim"}


def _score(photo, noun, name):
    """Relevance of a stock photo to a product; None when the title does not name the product."""
    title = re.sub(r"[^a-z ]", " ", (photo.get("title") or "").casefold())
    compact = title.replace(" ", "")
    stem = re.sub(r"[^a-z]", "", noun.casefold())[:5]
    if not stem or stem not in compact or _AVOID.search(photo.get("title") or ""):
        return None
    words = [w for w in re.findall(r"[a-z]+", name.casefold()) if len(w) > 2]
    # The product's own main word must appear too ("L-shaped sofa" needs "sofa", "Battery replacement" needs
    # "replacement"), so loosely related photos are rejected; the app shows the product icon instead.
    last = re.sub(r"[^a-z]", "", (words[-1] if words else ""))[:5]
    if last and last not in _LOOSE_LAST and last not in compact:
        return None
    score = sum(2 for w in words if w[:5] in compact)
    score += {"stocksnap": 3, "wordpress": 3, "nappy": 2}.get(photo.get("source"), 0)
    score += 1 if re.search(r"(?:photo|free|homemade|fresh)", title) else 0
    return score


def _licence(photo):
    code, version = str(photo.get("license", "")).lower(), photo.get("license_version") or ""
    if code == "cc0":
        return "CC0 " + version
    if code == "pdm":
        return "Public Domain"
    return f"CC {code.upper()} {version}".strip()


def _queries(item):
    noun = str(item.get("head_noun") or item.get("name", "")).split()[-1]
    return noun, list(dict.fromkeys([str(item.get("search_term") or item.get("name", "")), noun]))


def _choice(photo, url):
    landing = str(photo.get("foreign_landing_url") or "")
    return {"id": photo.get("id"), "image_url": url, "title": (photo.get("title") or "")[:120], "image_credit": {
        "name": photo.get("creator") or "Unknown photographer",
        "url": str(photo.get("creator_url") or landing),
        "source_url": landing,
        "source": (photo.get("source") or "Openverse").title(),
        "license": _licence(photo),
    }}


def _assign_openverse(catalog, result, live=True):
    cache = _cache_read()
    todo = [item for item in catalog if str(item.get("search_term") or item.get("name", "")).casefold() not in cache]
    queries = list(dict.fromkeys(q for item in todo for q in _queries(item)[1])) if live else []
    found = {}
    try:
        # Searches run together; picking is sequential so every product gets a different photo.
        with ThreadPoolExecutor(max_workers=8) as pool:
            found = dict(zip(queries, pool.map(_openverse_search, queries)))
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        result["status"] = "Photo search unavailable; product icons are shown instead."
    # Check that the best few candidates per product actually load, all at once, before picking.
    candidates = {}
    for item in todo:
        noun, item_queries = _queries(item)
        name = str(item.get("search_term") or item.get("name", ""))
        ranked = []
        for query in item_queries:
            scored = sorted(((_score(p, noun, name), i, p) for i, p in enumerate(found.get(query, []))),
                            key=lambda t: (-(t[0] if t[0] is not None else -99), t[1]))
            ranked += [p for score, _, p in scored if score is not None]
        candidates[id(item)] = ranked
    urls = list(dict.fromkeys(_sized(str(p.get("url") or "")) for ranked in candidates.values() for p in ranked[:4]))
    urls = [u for u in urls if urlsplit(u).scheme == "https"]
    with ThreadPoolExecutor(max_workers=8) as pool:
        loads = dict(zip(urls, pool.map(_image_loads, urls))) if urls else {}
    used, updates = set(), {}
    for item in catalog:
        key = str(item.get("search_term") or item.get("name", "")).casefold()
        choice = cache.get(key)
        if choice and not choice.get("image_url"):
            continue  # reviewed: no suitable photo exists, the product icon is shown instead
        if choice and choice.get("id") in used:
            choice = None
        if not choice and found:
            for photo in candidates.get(id(item), []):
                url = _sized(str(photo.get("url") or ""))
                if photo.get("id") in used or urlsplit(url).scheme != "https":
                    continue
                if loads.get(url, None) is False or (url not in loads and not _image_loads(url)):
                    continue
                choice = updates[key] = _choice(photo, url)
                break
        if choice:
            used.add(choice.get("id"))
            item["image_url"] = choice["image_url"]
            item["image_credit"] = choice["image_credit"]
            result["matched"] += 1
    if updates:
        _cache_write(updates)
    if result["matched"]:
        result.update(provider="Openverse (Creative Commons)")
    result["fallback"] = len(catalog) - result["matched"]
    return result


# Product photography: searches short product labels, saves stable URLs and credits, and retains existing photos if search fails.
def assign_product_images(spec):
    """Save one stable selection per product, retaining original images on failure."""
    catalog = spec.get("products", [])
    result = {"provider": "existing catalog", "matched": 0, "fallback": len(catalog)}
    key = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
    if not catalog:
        return result
    if not key:
        # JINIE_IMAGE_SEARCH=0: offline, photo library only (no network calls).
        return _assign_openverse(catalog, result, live=os.getenv("JINIE_IMAGE_SEARCH", "1") != "0")
    # Search only short product labels, never the customer's full/private brief.
    def query(item):
        words = re.findall(r"[\w-]+", str(item.get("name", "")) + " " + str(item.get("category", "")))
        return " ".join(words[:16])
    queries = list(dict.fromkeys(query(item) for item in catalog if query(item)))[:4]
    try:
        matches = _search_batch(tuple(queries), sha256(key.encode()).hexdigest())
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        result["status"] = "Search unavailable; existing photos retained."
        return result
    used, downloads = set(), []
    for item in catalog:
        for photo in matches.get(query(item), []):
            url = photo.get("urls", {}).get("small", "")
            user = photo.get("user", {})
            profile = user.get("links", {}).get("html", "")
            page = photo.get("links", {}).get("html", "")
            download = photo.get("links", {}).get("download_location", "")
            if photo.get("id") in used or not (
                _allowed_url(url, "images.unsplash.com") and _allowed_url(profile, "unsplash.com")
                and _allowed_url(page, "unsplash.com") and _allowed_url(download, "api.unsplash.com")
                and user.get("name")
            ):
                continue
            item["image_url"] = url  # Preserve Unsplash's tracking parameters.
            item["image_credit"] = {"name": user["name"], "url": _credit_url(profile), "source_url": _credit_url(page),
                                    "source": "Unsplash"}
            used.add(photo.get("id"))
            downloads.append(download)
            result["matched"] += 1
            break
    result.update(provider="Unsplash", fallback=len(catalog) - result["matched"])
    if downloads:
        Thread(target=_track, args=(downloads,), daemon=True, name="jinie-photo-tracking").start()
    return result
