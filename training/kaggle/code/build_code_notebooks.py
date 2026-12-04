"""Build 02_code_data_kaggle.ipynb and 03_code_train_kaggle.ipynb from the tested source files.

    python training/kaggle/code/build_code_notebooks.py
"""
import base64
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
COMMON = HERE.parent / "common"


def md(text):
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n")}


def code(text):
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": text.strip("\n")}


def embed(name, folder=HERE):
    return code(f"%%writefile {name}\n" + (folder / name).read_text(encoding="utf-8"))


def save(cells, name):
    for cell in cells:
        cell["source"] = cell["source"].splitlines(keepends=True)
    nb = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                                       "language_info": {"name": "python"}}, "nbformat": 4, "nbformat_minor": 5}
    (HERE / name).write_text(json.dumps(nb, indent=1, ensure_ascii=False), encoding="utf-8")
    print("Wrote", HERE / name)


HELPERS = r'''
import subprocess, sys, os, json, glob, shutil
def stream(cmd, cwd=None, env=None, shell=False):
    print("$", cmd if isinstance(cmd, str) else " ".join(map(str, cmd)), flush=True)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=cwd,
                            env=env, shell=shell)
    for line in proc.stdout:
        print(line, end="", flush=True)
    return proc.wait()

NODE_DIR = "/kaggle/tmp/node"
RN_DIR = "/kaggle/tmp/rn"   # esbuild lives here, outside /kaggle/working
def ensure_node():
    if shutil.which("node") is None and not os.path.exists(f"{NODE_DIR}/bin/node"):
        stream(f"mkdir -p {NODE_DIR} && curl -fsSL https://nodejs.org/dist/v22.12.0/node-v22.12.0-linux-x64.tar.xz"
               f" | tar -xJ -C {NODE_DIR} --strip-components=1", shell=True)
    if os.path.exists(f"{NODE_DIR}/bin"):
        os.environ["PATH"] = f"{NODE_DIR}/bin:" + os.environ["PATH"]
    os.makedirs(RN_DIR, exist_ok=True)
    stream("npm init -y >/dev/null && npm i --no-audit --no-fund --silent esbuild@0.24", cwd=RN_DIR, shell=True)
    shutil.copy("rn_validate.mjs", f"{RN_DIR}/rn_validate.mjs")
    stream(["node", "--version"])

def validate(inp, out):
    assert stream(["node", f"{RN_DIR}/rn_validate.mjs", os.path.abspath(inp), os.path.abspath(out)], cwd=RN_DIR) == 0
'''

# ---------------------------------------------------------------- 02: dataset
seed_rows = [json.loads(l) for l in (ROOT / "training/data/code.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
seed = gzip.compress("\n".join(json.dumps({"component": r["component"], "code": r["code"]}) for r in seed_rows).encode())
seed_b64 = base64.b64encode(seed).decode()

data_cells = [
    md("""
# Jinie — Code dataset (React Native) · free Kaggle pipeline

1. Streams **real React Native components** from `bigcode/the-stack-dedup` (permissively licensed GitHub code).
2. Keeps self-contained function components (imports only `react`, `react-native`, `@expo/vector-icons`),
   validated and normalised with **esbuild** — the same engine Jinie's backend uses.
3. Adds Jinie's own 20 catalogue components (embedded below).
4. **Qwen2.5-7B-Instruct** (local, free) writes a natural-language request for every component.
5. Saves `code_dataset.jsonl` → used as input by notebook 03.

**Before running:**
- Settings → Accelerator **GPU T4 x2**, Internet **On**.
- On huggingface.co open `bigcode/the-stack-dedup` and **accept the terms**.
- Add-ons → Secrets → add `HF_TOKEN` (your HF read token) and switch it **on** for this notebook.

Trial first: set `TRIAL = True`, Run All (~20 min). Then `TRIAL = False` → **Save & Run All (Commit)** (~4–6 h).
"""),
    code("""
# ---- Configuration ----
TRIAL = False
TARGET = 42000                     # candidates before validation (~30k+ survive)
PLAN = "jsx:7,typescript:30,javascript:90"   # folder:max_shards (stops early when TARGET is reached)
JINIE_DESCRIPTIONS = 3             # requests written per Jinie component variant
GEN_MODEL = "Qwen/Qwen2.5-7B-Instruct"
WORK = "/kaggle/working"
VENV = "/kaggle/tmp/vllm-env"
if TRIAL:
    TARGET, PLAN, JINIE_DESCRIPTIONS = 300, "jsx:1", 1
"""),
    embed("code_data.py"),
    embed("code_collect.py"),
    embed("rn_validate.mjs"),
    embed("llm_batch.py", COMMON),
    code(f'''
# Jinie's own catalogue components (from training/data/code.jsonl), gzip+base64.
import base64, gzip
SEED_B64 = "{seed_b64}"
open("jinie_seed.jsonl", "w", encoding="utf-8").write(gzip.decompress(base64.b64decode(SEED_B64)).decode())
print(sum(1 for _ in open("jinie_seed.jsonl")), "seed rows")
'''),
    md("## 1 · Install (Node + esbuild, vLLM in an isolated venv) and load the HF token"),
    code(HELPERS + '''
try:
    from kaggle_secrets import UserSecretsClient
    os.environ["HF_TOKEN"] = UserSecretsClient().get_secret("HF_TOKEN")
except Exception as exc:
    raise SystemExit("Add the HF_TOKEN secret (Add-ons → Secrets) and attach it to this notebook") from exc
stream([sys.executable, "-m", "pip", "install", "-q", "huggingface_hub>=0.25", "pyarrow"])
ensure_node()
ENGINE = "vllm"
if stream(f"pip install -q uv && uv venv -q {VENV} && uv pip install -q --python {VENV}/bin/python vllm", shell=True) != 0:
    ENGINE = "hf"
print("Generation engine:", ENGINE)
'''),
    md("## 2 · Collect React Native components from The Stack (CPU/network, ~1–2 h)"),
    code('''
assert stream([sys.executable, "code_collect.py", "--out", f"{WORK}/candidates.jsonl", "--target", str(TARGET),
               "--plan", PLAN], env=dict(os.environ)) == 0
'''),
    md("## 3 · Validate + normalise with esbuild; merge Jinie components"),
    code('''
import random
from collections import Counter
import code_data as C
rng = random.Random(42)
stack = [json.loads(l) for l in open(f"{WORK}/candidates.jsonl", encoding="utf-8")]
jinie = C.jinie_rows([json.loads(l) for l in open("jinie_seed.jsonl", encoding="utf-8")], rng)
if TRIAL:
    jinie = jinie[:60]
rows = {r["id"]: r for r in stack + jinie}
with open(f"{WORK}/to_validate.jsonl", "w", encoding="utf-8") as f:
    for r in rows.values():
        f.write(json.dumps({"id": r["id"], "code": r["code"], "ext": r["ext"]}) + "\\n")
validate(f"{WORK}/to_validate.jsonl", f"{WORK}/validated.jsonl")
valid, seen, errors = [], set(), Counter()
for line in open(f"{WORK}/validated.jsonl", encoding="utf-8"):
    res = json.loads(line)
    if not res["ok"]:
        errors[res["error"][:50]] += 1; continue
    key = C.content_key(res["code"])
    if key in seen:
        errors["duplicate after normalisation"] += 1; continue
    seen.add(key)
    row = dict(rows[res["id"]], code=res["code"])
    row["name"] = row.get("name") or C.component_name(res["code"])
    valid.append(row)
print(Counter(r["source"] for r in valid), errors.most_common(8))
'''),
    md("## 4 · Qwen writes a request for every component (GPU, ~2–3 h)"),
    code('''
if ENGINE == "hf":   # transformers fallback is ~10x slower: keep the run inside Kaggle's 12h limit
    print("WARNING: vLLM unavailable -> describing at most 5000 GitHub components")
    valid = [r for r in valid if r["source"] == "jinie"] + [r for r in valid if r["source"] != "jinie"][:5000]
valid = [r for r in valid if len(r["code"]) <= 10000]
jobs = []
for r in valid:
    n = JINIE_DESCRIPTIONS if r["source"] == "jinie" else 1
    for k in range(n):
        jobs.append({"id": f"{r['id']}#d{k}", "system": C.DESCRIBE_SYSTEM,
                     "user": C.describe_prompt(r["code"], random.Random(f"{r['id']}{k}"), r.get("name")),
                     "temperature": 0.8, "max_tokens": 320})
with open(f"{WORK}/jobs_describe.jsonl", "w", encoding="utf-8") as f:
    f.write("\\n".join(json.dumps(j) for j in jobs))
print(len(jobs), "description jobs. Example:\\n", jobs[0]["user"][-700:])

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

run_batch(f"{WORK}/jobs_describe.jsonl", f"{WORK}/descriptions.jsonl", ENGINE, extra=["--max-model-len", "6144"],
          hf_extra=["--hf-batch", "8", "--limit", "8000"])
'''),
    md("## 5 · Assemble `code_dataset.jsonl` (splits by repository → test repos are never seen in training)"),
    code('''
by_id = {r["id"]: r for r in valid}
dataset, rejected = [], 0
for line in open(f"{WORK}/descriptions.jsonl", encoding="utf-8"):
    res = json.loads(line)
    text = C.clean_description(res["text"])
    if not text:
        rejected += 1; continue
    r = by_id[res["id"].split("#")[0]]
    dataset.append({"id": res["id"], "description": text, "code": r["code"], "source": r["source"],
                    "repo": r["repo"], "name": r.get("name"), "split": C.split_for(r["group"])})
open(f"{WORK}/code_dataset.jsonl", "w", encoding="utf-8").write("\\n".join(json.dumps(d, ensure_ascii=False) for d in dataset))
stats = {"pairs": len(dataset), "rejected_descriptions": rejected,
         "by_source": Counter(d["source"] for d in dataset), "by_split": Counter(d["split"] for d in dataset),
         "repos": len({d["repo"] for d in dataset}), "generator": GEN_MODEL}
json.dump(stats, open(f"{WORK}/code_dataset_stats.json", "w"), indent=1, default=dict)
print(json.dumps(stats, indent=1, default=dict))
for d in random.Random(1).sample(dataset, 3):
    print("\\n=== REQUEST:", d["description"], "\\n--- CODE:\\n", d["code"][:800])
for name in ["candidates.jsonl", "to_validate.jsonl", "validated.jsonl", "jobs_describe.jsonl"]:
    os.remove(f"{WORK}/{name}")   # keep the output small; descriptions.jsonl is kept for resuming
'''),
]
save(data_cells, "02_code_data_kaggle.ipynb")

# ---------------------------------------------------------------- 03: training
train_cells = [
    md("""
# Jinie — Code model · LoRA fine-tune of Qwen2.5-Coder-1.5B-Instruct

**Before running:**
- Settings → Accelerator **GPU T4 x2**, Internet **On**.
- **Add Input → Notebooks →** select your *02 code dataset* notebook (its `code_dataset.jsonl` is found automatically).
- To **resume** a run stopped by the time limit, also add *this* notebook's previous version as input.

Trial first: `TRIAL = True`, Run All (~25 min). Then `TRIAL = False` → **Save & Run All (Commit)** (~10–11 h).
Download `code_model.zip` from Output → unzip into `Jinie/models/code/` (replace the old folder).
"""),
    code("""
# ---- Configuration ----
TRIAL = False
BASE = "Qwen/Qwen2.5-Coder-1.5B-Instruct"   # "Qwen/Qwen2.5-Coder-0.5B-Instruct" = 3x faster on CPU, a bit weaker
EPOCHS = 2
MAX_HOURS = 8.0          # training stops & saves here; merge + evaluation need ~2 h more (Kaggle limit 12 h)
EVAL_N = 200
HF_REPO = None           # e.g. "your-username/jinie-code" (private) to back up the model
WORK = "/kaggle/working"
if TRIAL:
    EPOCHS, MAX_HOURS, EVAL_N = 1, 0.25, 16
"""),
    embed("code_data.py"),
    embed("code_train.py"),
    embed("code_eval.py"),
    embed("rn_validate.mjs"),
    md("## 1 · Install"),
    code(HELPERS + '''
stream([sys.executable, "-m", "pip", "install", "-q", "transformers==4.57.1", "peft>=0.13,<1", "accelerate>=1,<2", "sacrebleu"])
ensure_node()
DATA = sorted(glob.glob("/kaggle/input/**/code_dataset.jsonl", recursive=True))
assert DATA, "Add notebook 02's output as an input (Add Input → Notebooks)"
DATA = DATA[0]
RESUME = sorted(glob.glob("/kaggle/input/**/run/checkpoints", recursive=True))
print("dataset:", DATA, "| resume from:", RESUME or "none")
import torch; print("GPUs:", torch.cuda.device_count())
'''),
    md("## 2 · Train (LoRA, both GPUs via torchrun; saves checkpoints; stops safely at MAX_HOURS)"),
    code('''
cmd = ["torchrun", f"--nproc_per_node={max(1, torch.cuda.device_count())}", "code_train.py", "train",
       "--data", DATA, "--out", f"{WORK}/run", "--base", BASE, "--epochs", str(EPOCHS), "--max-hours", str(MAX_HOURS)]
if RESUME:
    cmd += ["--resume-dir", RESUME[0]]
if TRIAL:
    cmd += ["--limit", "800"]
assert stream(cmd) == 0
print(open(f"{WORK}/run/train_status.json").read())
'''),
    md("## 3 · Merge LoRA into the base model → backend-ready `code_model/`"),
    code('''
assert stream([sys.executable, "code_train.py", "merge", "--out", f"{WORK}/run", "--export", f"{WORK}/code_model"]) == 0
'''),
    md("## 4 · Evaluate on held-out repositories: fine-tuned vs. untouched base model"),
    code('''
report = {}
for tag, model in [("finetuned", f"{WORK}/code_model"), ("base", BASE)]:
    preds = f"{WORK}/preds_{tag}.jsonl"
    assert stream([sys.executable, "code_eval.py", "--model", model, "--data", DATA, "--out", preds, "--n", str(EVAL_N)]) == 0
    validate(preds, preds.replace(".jsonl", ".checked.jsonl"))
    from code_eval import score
    report[tag] = score(preds, preds.replace(".jsonl", ".checked.jsonl"))
report["train_status"] = json.load(open(f"{WORK}/run/train_status.json"))
report["dataset_stats"] = json.load(open(glob.glob(os.path.dirname(DATA) + "/code_dataset_stats.json")[0])) if glob.glob(os.path.dirname(DATA) + "/code_dataset_stats.json") else None
json.dump(report, open(f"{WORK}/code_model/metrics.json", "w"), indent=1)
print(json.dumps({k: v for k, v in report.items() if k in ("finetuned", "base")}, indent=1))
sample = json.loads(open(f"{WORK}/preds_finetuned.jsonl").readline())
print("\\nREQUEST:", sample["description"], "\\n\\nGENERATED:\\n", sample["code"])
'''),
    md("## 5 · Export (`code_model.zip` in the Output tab) and optional HF backup"),
    code('''
shutil.make_archive(f"{WORK}/code_model", "zip", f"{WORK}/code_model")
print(round(os.path.getsize(f"{WORK}/code_model.zip") / 1e9, 2), "GB")
if HF_REPO:
    from kaggle_secrets import UserSecretsClient
    from huggingface_hub import HfApi
    api = HfApi(token=UserSecretsClient().get_secret("HF_TOKEN"))
    api.create_repo(HF_REPO, private=True, exist_ok=True)
    api.upload_folder(folder_path=f"{WORK}/code_model", repo_id=HF_REPO)
    print("Pushed to", HF_REPO)
'''),
]
save(train_cells, "03_code_train_kaggle.ipynb")
