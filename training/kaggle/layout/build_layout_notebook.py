"""Build 04_layout_kaggle.ipynb (CPU only) from the tested source files.

    python training/kaggle/layout/build_layout_notebook.py
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def md(text):
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n")}


def code(text):
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": text.strip("\n")}


def embed(name):
    return code(f"%%writefile {name}\n" + (HERE / name).read_text(encoding="utf-8"))


cells = [
    md("""
# Jinie — Layout recommender (Random Forest) on real app screens · CPU only

Data: **RICO** — 66k real Android app screens (semantic annotations + screenshots) and **Enrico** human topics.
- Layout label (grid / cards / editorial) is measured from each screen's **geometry**.
- Model inputs come from independent signals: **business** (Play Store category + app name),
  **page** (screen text & components, Enrico topic when available), **style** (screenshot colours).
- Random Forest (exported, as in the proposal) vs. LightGBM, majority and Jinie's rule fallback.

**Settings:** Accelerator **None** (CPU is enough — saves GPU quota), Internet **On**.
Trial: `TRIAL = True` (~10 min). Full: **Save & Run All (Commit)** (~40–70 min).
Download `layout_model.zip` → put `layout.joblib` and `layout_metrics.json` into `Jinie/models/`.
"""),
    code("""
TRIAL = False
WORK = "/kaggle/working"
TMP = "/kaggle/tmp/rico"
RICO = "https://storage.googleapis.com/crowdstf-rico-uiuc-4540/rico_dataset_v0.1/"
ENRICO = "https://raw.githubusercontent.com/luileito/enrico/master/design_topics.csv"
"""),
    embed("layout_data.py"),
    embed("layout_train.py"),
    md("## 1 · Install (scikit-learn pinned to the backend's version so the model loads there)"),
    code("""
import subprocess, sys, os, json, csv, io, random, urllib.request, zipfile, tarfile, time
from collections import Counter
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "scikit-learn==1.8.0", "lightgbm", "joblib", "pillow"], check=True)
os.makedirs(TMP, exist_ok=True)
"""),
    md("## 2 · Download RICO metadata, semantic annotations (158 MB) and Enrico topics"),
    code("""
def fetch(url, path):
    if not os.path.exists(path):
        urllib.request.urlretrieve(url, path)
    return path
apps = {a["App Package Name"]: a for a in csv.DictReader(open(fetch(RICO + "app_details.csv", f"{TMP}/apps.csv"), encoding="utf-8"))}
uis = {u["UI Number"]: u["App Package Name"] for u in csv.DictReader(open(fetch(RICO + "ui_details.csv", f"{TMP}/uis.csv"), encoding="utf-8"))}
enrico = {r["screen_id"]: r["topic"] for r in csv.DictReader(open(fetch(ENRICO, f"{TMP}/enrico.csv"), encoding="utf-8"))}
fetch(RICO + "semantic_annotations.zip", f"{TMP}/semantic.zip")
print(len(apps), "apps,", len(uis), "screens,", len(enrico), "Enrico labels")
"""),
    md("## 3 · Pass 1 — label every screen: business, page, layout (geometry), density"),
    code("""
import layout_data as L
rows, skipped = [], Counter()
with zipfile.ZipFile(f"{TMP}/semantic.zip") as z:
    names = [n for n in z.namelist() if n.endswith(".json")]
    if TRIAL:
        names = names[:3000]
    for i, name in enumerate(names):
        sid = name.split("/")[-1][:-5]
        app = uis.get(sid)
        meta = apps.get(app)
        if not meta:
            skipped["no_app_metadata"] += 1; continue
        tree = json.loads(z.read(name))
        layout = L.layout_label(tree)
        page = L.page_type(tree, enrico.get(sid))
        if not layout or not page:
            skipped["no_layout" if not layout else "no_page"] += 1; continue
        rows.append({"id": sid, "app": app, "category": meta["Category"],
                     "business": L.map_business(meta["Play Store Name"], app, meta["Category"]),
                     "page": page, "layout": layout, "density": L.density(tree),
                     "items": len(L.content_items(tree)), "enrico": enrico.get(sid)})
        if i % 5000 == 0:
            print(i, len(rows), dict(skipped), flush=True)
print(len(rows), "labelled screens;", dict(skipped))
print("layout:", Counter(r["layout"] for r in rows), "\\npage:", Counter(r["page"] for r in rows))
print("business:", Counter(r["business"] for r in rows).most_common())
en = [r for r in rows if r["enrico"]]
print("Sanity vs human Enrico topics (topic, layout):", Counter((r["enrico"], r["layout"]) for r in en).most_common(12))
"""),
    md("## 4 · Pass 2 — stream the 6.5 GB screenshot archive once; measure colours of labelled screens"),
    code("""
import numpy as np
from PIL import Image
want = {r["id"] for r in rows}
layout_of = {r["id"]: r["layout"] for r in rows}
per_layout = Counter()   # audit sheet: first 16 screens of each layout met in the archive
stats, thumbs, t0, read_bytes = {}, {}, time.time(), 0
try:
    with urllib.request.urlopen(RICO + "unique_uis.tar.gz") as resp, tarfile.open(fileobj=resp, mode="r|gz") as tar:
        for k, m in enumerate(tar):
            read_bytes += m.size
            if TRIAL and read_bytes > 4e8:
                break
            if not m.name.endswith(".jpg"):
                continue
            sid = m.name.split("/")[-1][:-4]
            if sid not in want:
                continue
            img = Image.open(tar.extractfile(m)).convert("RGB")
            stats[sid] = L.style_from_pixels(np.asarray(img.resize((72, 128))), None)[1]
            if per_layout[layout_of[sid]] < 16:
                per_layout[layout_of[sid]] += 1
                thumbs[sid] = img.resize((180, 320))
            if len(stats) % 2000 == 0:
                print(len(stats), "/", len(want), f"{time.time() - t0:.0f}s", flush=True)
except Exception as exc:   # keep what we have; rows without pixels get style 'neutral'
    print("Screenshot stream stopped early:", type(exc).__name__, exc)
print(len(stats), "screenshots measured of", len(want))
"""),
    md("## 5 · Assign styles (thresholds from this data's own colour distribution) and save the dataset"),
    code("""
colorful = np.array([s["colorfulness"] for s in stats.values()]) if stats else np.array([0.0])
thresholds = {"playful": float(np.percentile(colorful, 75)), "minimal": float(np.percentile(colorful, 45))}
for r in rows:
    r["style"] = L.style_from_stats(stats.get(r["id"]), thresholds)
    r["pixels"] = stats.get(r["id"])
print("thresholds", thresholds, "\\nstyle:", Counter(r["style"] for r in rows))
print("style x layout:", Counter((r["style"], r["layout"]) for r in rows).most_common(12))
open(f"{WORK}/layouts_rico.jsonl", "w").write("\\n".join(json.dumps(r) for r in rows))
"""),
    md("## 6 · Visual audit sheet (spot-check the automatic labels)"),
    code("""
from PIL import ImageDraw
by_id = {r["id"]: r for r in rows}
ids = sorted(thumbs, key=lambda i: by_id[i]["layout"])
if not ids:
    print("No screenshots matched labelled screens (normal in a small TRIAL) - audit sheet skipped.")
else:
    cols = 8
    sheet = Image.new("RGB", (cols * 190, ((len(ids) + cols - 1) // cols) * 360), "white")
    draw = ImageDraw.Draw(sheet)
    for n, sid in enumerate(ids):
        x, y = (n % cols) * 190, (n // cols) * 360
        sheet.paste(thumbs[sid], (x + 5, y + 5))
        r = by_id[sid]
        draw.text((x + 5, y + 328), f"{r['layout']} | {r['page']}", fill="black")
        draw.text((x + 5, y + 342), f"{r['style']} | {r['business']}", fill="gray")
    sheet.save(f"{WORK}/layout_audit.png")
    display(sheet.resize((sheet.width // 2, sheet.height // 2)))
print(len(ids), "screens on the audit sheet")
"""),
    md("## 7 · Train Random Forest (+ LightGBM comparison), app-level splits"),
    code("""
os.makedirs(f"{WORK}/layout_model", exist_ok=True)
subprocess.run([sys.executable, "layout_train.py", "--data", f"{WORK}/layouts_rico.jsonl",
                "--out", f"{WORK}/layout_model"], check=True)
json.dump({"thresholds": thresholds, "screens_labelled": len(rows), "screenshots_measured": len(stats)},
          open(f"{WORK}/layout_model/layout_dataset_stats.json", "w"), indent=1)
import shutil
if os.path.exists(f"{WORK}/layout_audit.png"):
    shutil.copy(f"{WORK}/layout_audit.png", f"{WORK}/layout_model/layout_audit.png")
shutil.make_archive(f"{WORK}/layout_model", "zip", f"{WORK}/layout_model")
print(open(f"{WORK}/layout_model/layout_metrics.json").read()[:2500])
"""),
]
for cell in cells:
    cell["source"] = cell["source"].splitlines(keepends=True)
nb = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                                   "language_info": {"name": "python"}}, "nbformat": 4, "nbformat_minor": 5}
(HERE / "04_layout_kaggle.ipynb").write_text(json.dumps(nb, indent=1, ensure_ascii=False), encoding="utf-8")
print("Wrote", HERE / "04_layout_kaggle.ipynb")
