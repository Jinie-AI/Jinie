# Code model: local training (no Kaggle, no GPU, no paid API)

Fine-tunes **Qwen2.5-Coder-0.5B-Instruct** with LoRA to write self-contained React Native components from a
plain-English request, on a normal PC CPU. Everything is free; no language-model API is used.

## Pipeline
| Step | Script | What it does |
|---|---|---|
| 1. Collect | `collect_github.py` | GitHub's public search finds React Native UI/example/template repositories with permissive licences (MIT, Apache-2.0, BSD, ISC, Unlicense, CC0). Each is shallow-cloned; files must be function components with a default export that import only `react`, `react-native` and `@expo/vector-icons`. The official React Native docs add their runnable examples. |
| 2. Bundle | `bundle_local.mjs` | Components that import their own repo's local files (styles, constants, small sub-components) are inlined into one self-contained component with esbuild. `react-native-vector-icons` imports become the identical `@expo/vector-icons` sets. |
| 3. Build | `build_dataset.py` | esbuild validation and normalisation (`training/kaggle/code/rn_validate.mjs`; TS stripped, JSX preserved, React in scope), de-duplication, a developer-style request written from each component's own code (name, props, visible text, building blocks, behaviour), Jinie's catalogue components added, and a **split by repository** so test components come from projects never seen in training. |
| 4. Train | `training/kaggle/code/code_train.py` | LoRA (r=16, all attention and MLP projections), loss on the code tokens only, cosine schedule, checkpoints, time guard. |
| 5. Merge + evaluate | `code_train.py merge`, `code_eval.py` | Merges LoRA into the base model and compares the fine-tuned and base models on the held-out test set: valid-component rate (esbuild check) and chrF similarity to the reference. |

## Commands (from the repository root; data and models on D: because C: is nearly full)
```
set HF_HOME=D:/Jinie-models/hf-cache
python training/local/collect_github.py --work D:/Jinie-models/repos --out D:/Jinie-models/data/candidates.jsonl
python training/local/build_dataset.py --candidates D:/Jinie-models/data/all_candidates.jsonl --out D:/Jinie-models/data/code_dataset.jsonl --jinie-max 700
cd training/kaggle/code
python code_train.py train --data D:/Jinie-models/data/code_dataset.jsonl --out D:/Jinie-models/run --base Qwen/Qwen2.5-Coder-0.5B-Instruct --epochs 1 --batch-size 1 --grad-accum 8 --max-len 1280 --val-size 32 --workers 0 --no-grad-ckpt
python code_train.py merge --out D:/Jinie-models/run --export D:/Jinie-models/code
```
The backend loads the model from `JINIE_CODE_DIR` (set in `backend/.env`, e.g. `JINIE_CODE_DIR=D:/Jinie-models/code`), or
from `models/code` when that is unset. `models/code` in the repository holds the config, tokenizer and `metrics.json`;
the 1 GB `model.safetensors` is not committed.

## Results (CPU run, 6 Dec 2026)
997 rows (297 GitHub components from 74 repositories + 700 Jinie), split by repository; 104 steps, 2.1 hours.
Training loss 0.98 → 0.27, validation loss 0.70. Test set: 35 components from projects never seen in training.

| Model | Valid components | chrF vs real code (all) | chrF Jinie | chrF GitHub |
|---|---|---|---|---|
| Qwen2.5-Coder-0.5B base | 100% | 34.2 | 45.8 | 27.6 |
| **Fine-tuned (Jinie)** | 97.1% | **40.2** | **69.4** | 23.5 |

The fine-tuned model follows Jinie's component conventions far better (chrF +23.6 on Jinie components) and writes
shorter, focused components; it is slightly below the base model on GitHub-style components, where the small
training set (297 examples) limits it.

The Kaggle notebooks in `training/kaggle/code` are the GPU version of the same pipeline (Qwen2.5-Coder-1.5B,
The Stack, LLM-written requests).
