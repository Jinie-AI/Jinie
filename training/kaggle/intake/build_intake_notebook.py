"""Build 01_intake_kaggle.ipynb from the tested .py files (single source of truth).

    python training/kaggle/intake/build_intake_notebook.py
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def md(text):
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n")}


def code(text):
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": text.strip("\n")}


def embed(name, folder=HERE):
    return code(f"%%writefile {name}\n" + (folder / name).read_text(encoding="utf-8"))


cells = [
    md("""
# Jinie — Intake model (English) · free Kaggle pipeline

1. Generates ~30k English app briefs with **Qwen2.5-7B-Instruct** (local, free) from sampled label specs.
2. A second Qwen pass **judges** every brief and drops ones that do not express their labels.
3. Fine-tunes **microsoft/deberta-v3-base** (multi-label, 32 labels matching the Jinie backend).
4. Exports `intake_model.zip` → unzip into `Jinie/models/intake/`.

**Before running:** Settings → Accelerator **GPU T4 x2**, Internet **On**.
Optional: Add-ons → Secrets → `HF_TOKEN` (write token) and set `HF_REPO` below to back up the model.

**Run it with _Save Version → Save & Run All (Commit)_** so it keeps running (up to 12h) after you close the tab.
Generation is resumable: if a session dies, rerun and finished briefs are skipped.
"""),
    code("""
# ---- Configuration ----
N_SPECS = 36000            # ~30k survive cleaning + judge
GEN_MODEL = "Qwen/Qwen2.5-7B-Instruct"
USE_JUDGE = True
HF_MAX_SPECS = 12000       # cap if vLLM is unavailable and the slow transformers fallback is used
EPOCHS = 4
HF_REPO = None             # e.g. "your-username/jinie-intake" (private) to push the model
WORK = "/kaggle/working"
VENV = "/kaggle/tmp/vllm-env"
"""),
    embed("intake_data.py"),
    embed("llm_batch.py", HERE.parent / "common"),
    embed("intake_train.py"),
    md("## 1 · Install (training deps in the main env, vLLM in an isolated venv)"),
    code("""
import subprocess, sys, os
def stream(cmd, **kw):
    print("$", " ".join(cmd) if isinstance(cmd, list) else cmd, flush=True)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **kw)
    for line in proc.stdout:
        print(line, end="", flush=True)
    return proc.wait()

# Pinned to the Jinie backend's transformers version so the saved model loads there unchanged.
stream([sys.executable, "-m", "pip", "install", "-q", "transformers==4.57.1", "datasets>=3,<5",
        "accelerate>=1,<2", "sentencepiece", "protobuf", "scikit-learn"])
ENGINE = "vllm"
ok = stream(f"pip install -q uv && uv venv -q {VENV} && uv pip install -q --python {VENV}/bin/python vllm", shell=True) == 0
if not ok:
    ENGINE = "hf"
print("Generation engine:", ENGINE)
"""),
    md("## 2 · Sample label specs and generate briefs"),
    code("""
import json, random
from pathlib import Path
import intake_data as D

n = N_SPECS if ENGINE == "vllm" else min(N_SPECS, HF_MAX_SPECS)
specs = D.sample_specs(n, seed=42)
Path(f"{WORK}/specs.jsonl").write_text("\\n".join(json.dumps(s) for s in specs), encoding="utf-8")
with open(f"{WORK}/jobs_generate.jsonl", "w", encoding="utf-8") as f:
    for s in specs:
        f.write(json.dumps({"id": s["id"], "system": D.GEN_SYSTEM, "user": D.generation_prompt(s),
                            "temperature": 0.9, "max_tokens": 450}) + "\\n")
print(len(specs), "specs. Example prompt:\\n")
print(D.generation_prompt(specs[3]))
"""),
    code("""
LEGACY_VENV = "/kaggle/tmp/vllm-legacy"
def run_batch(jobs, out, engine, extra=(), hf_extra=()):
    # latest vLLM -> vLLM 0.6.6 (T4/Turing-safe) -> transformers. Each retry resumes finished ids.
    args = ["llm_batch.py", "--jobs", jobs, "--out", out, "--model", GEN_MODEL, *extra]
    if engine == "vllm":
        if stream([f"{VENV}/bin/python"] + args + ["--engine", "vllm"]) == 0:
            return
        print("Latest vLLM failed on this GPU -> trying vLLM 0.6.6 (T4-compatible)")
        ready = os.path.exists(f"{LEGACY_VENV}/bin/python") or stream(
            f"uv venv -q {LEGACY_VENV} && uv pip install -q --python {LEGACY_VENV}/bin/python vllm==0.6.6.post1", shell=True) == 0
        if ready and stream([f"{LEGACY_VENV}/bin/python"] + args + ["--engine", "vllm"]) == 0:
            return
        print("vLLM unavailable -> transformers fallback (slower, capped)")
    assert stream([sys.executable] + args + ["--engine", "hf", *hf_extra]) == 0, "generation failed"

run_batch(f"{WORK}/jobs_generate.jsonl", f"{WORK}/generated.jsonl", ENGINE, hf_extra=["--limit", str(HF_MAX_SPECS)])
"""),
    md("## 3 · Clean, lexical checks, then LLM judge"),
    code("""
from collections import Counter
spec_by_id = {s["id"]: s for s in specs}
generated = {}
for line in Path(f"{WORK}/generated.jsonl").read_text(encoding="utf-8").splitlines():
    row = json.loads(line); generated[row["id"]] = D.clean_generation(row["text"])
reasons, candidates = Counter(), {}
for sid, text in generated.items():
    reason = D.check_generation(spec_by_id[sid], text)
    reasons[reason or "ok"] += 1
    if not reason:
        candidates[sid] = text
print(reasons)
with open(f"{WORK}/jobs_judge.jsonl", "w", encoding="utf-8") as f:
    for sid, text in candidates.items():
        f.write(json.dumps({"id": sid, "system": D.JUDGE_SYSTEM, "user": D.judge_prompt(text),
                            "temperature": 0.0, "max_tokens": 160}) + "\\n")
if USE_JUDGE:
    run_batch(f"{WORK}/jobs_judge.jsonl", f"{WORK}/judged.jsonl", ENGINE)
"""),
    md("## 4 · Assemble the dataset (labels come from specs; judge only filters)"),
    code("""
verdicts = {}
if USE_JUDGE:
    for line in Path(f"{WORK}/judged.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line); verdicts[row["id"]] = D.parse_judge(row["text"])
rows, seen, stats = [], set(), Counter()
for sid, text in candidates.items():
    spec = spec_by_id[sid]
    if USE_JUDGE and not D.judge_agrees(spec, verdicts.get(sid)):
        stats["judge_reject"] += 1; continue
    key = D.normalized_key(text)
    if key in seen:
        stats["duplicate"] += 1; continue
    seen.add(key)
    rows.append({"id": sid, "text": text, "labels": D.labels_for(spec), "niche": spec["niche"],
                 "mode": spec["mode"], "business": spec["business"], "style": spec["style"],
                 "pages": spec["pages"], "negated": spec["negated"], "provenance": f"generated:{GEN_MODEL}"})
    stats["kept"] += 1
rows, test_niches = D.assign_splits(rows)
print(stats, Counter(r["split"] for r in rows))
print("Held-out test niches:", test_niches)
Path(f"{WORK}/intake_dataset.jsonl").write_text("\\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
for r in random.Random(0).sample(rows, 5):
    print("\\n---", r["labels"], "\\n", r["text"])
"""),
    md("## 5 · Train DeBERTa-v3 (~1h on T4)"),
    code("""
# Free vLLM GPU memory is automatic (it ran in a subprocess).
assert stream([sys.executable, "intake_train.py", "--data", f"{WORK}/intake_dataset.jsonl",
               "--out", f"{WORK}/intake_model", "--epochs", str(EPOCHS)]) == 0
"""),
    md("## 6 · Sanity check with the backend's own inference rules"),
    code("""
import torch, numpy as np
from transformers import AutoTokenizer, AutoModelForSequenceClassification
path = f"{WORK}/intake_model"
tok = AutoTokenizer.from_pretrained(path); model = AutoModelForSequenceClassification.from_pretrained(path).eval()
labels = json.load(open(f"{path}/labels.json")); thr = json.load(open(f"{path}/thresholds.json"))
examples = [
    "I run a small bakery and want customers to order cakes from their phone and pay on delivery.",
    "Need an app for my phone repair shop so people can see prices for screen fixes and call us.",
    "Luxury jewellery store app with product pages, a cart and checkout. No search please.",
    "fun colourful app for my kids clothes brand, people should be able to search and save their address",
    "A simple, clean app for my barber shop where clients can browse services and read about us.",
]
for text in examples:
    with torch.inference_mode():
        p = torch.sigmoid(model(**tok(text, return_tensors="pt")).logits)[0].numpy()
    picked = [l for l, v in zip(labels, p) if v >= thr.get(l, thr["default"])]
    print(f"\\n{text}\\n  -> {picked}")
"""),
    md("## 7 · Export (download `intake_model.zip` from the Output tab) and optional HF backup"),
    code("""
import shutil
for junk in ["intake_checkpoints"]:
    shutil.rmtree(f"{WORK}/{junk}", ignore_errors=True)
shutil.make_archive(f"{WORK}/intake_model", "zip", f"{WORK}/intake_model")
shutil.make_archive(f"{WORK}/intake_dataset", "zip", WORK, "intake_dataset.jsonl")
print(open(f"{WORK}/intake_model/metrics.json").read()[:3000])
if HF_REPO:
    from kaggle_secrets import UserSecretsClient
    from huggingface_hub import HfApi
    api = HfApi(token=UserSecretsClient().get_secret("HF_TOKEN"))
    api.create_repo(HF_REPO, private=True, exist_ok=True)
    api.upload_folder(folder_path=f"{WORK}/intake_model", repo_id=HF_REPO)
    print("Pushed to", HF_REPO)
"""),
]

notebook = {
    "cells": cells,
    "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                 "language_info": {"name": "python"}},
    "nbformat": 4, "nbformat_minor": 5,
}
for cell in notebook["cells"]:
    cell["source"] = cell["source"].splitlines(keepends=True)
out = HERE / "01_intake_kaggle.ipynb"
out.write_text(json.dumps(notebook, indent=1, ensure_ascii=False), encoding="utf-8")
print("Wrote", out)
