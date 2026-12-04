"""Build backend/studio/image_library.json: a checked product-photo library for every product Jinie knows.

Run from the project root:  .venv/Scripts/python scripts/build-image-library.py
Uses Openverse (free, no key) with pauses that stay inside its anonymous rate limits. Generated apps use this
library first, so most catalogues get photos instantly and offline; unknown products are still searched live.
"""
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from modules.utilities import store  # noqa: E402

store.DATA = Path(tempfile.mkdtemp(prefix="jinie-images-"))
from modules.component_generator import images  # noqa: E402
from modules.engine.catalog_builder import KNOWN  # noqa: E402

OUT = ROOT / "backend/studio/image_library.json"
library = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
images.LIBRARY_PATH = None  # build from live search only
for number, (key, (_, names)) in enumerate(KNOWN.items(), 1):
    todo = [n for n in names if n.casefold() not in library]
    if not todo:
        continue
    catalog = [{"id": str(i), "name": n, "search_term": n, "head_noun": key, "image_url": ""} for i, n in enumerate(todo)]
    try:
        images._assign_openverse(catalog, {"matched": 0})
    except Exception as exc:  # keep going; rerun the script to fill gaps
        print("skip", key, exc)
    cache = images._cache_read()
    for item in catalog:
        if item["search_term"].casefold() in cache:
            library[item["search_term"].casefold()] = cache[item["search_term"].casefold()]
    OUT.write_text(json.dumps(library, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"{number}/{len(KNOWN)} {key}: {sum(1 for i in catalog if i['image_url'])}/{len(catalog)}", flush=True)
    time.sleep(len(todo) * 1.3 + 1)  # ~2 searches per product; stay well under 100 requests/minute
print("library entries:", len(library))
