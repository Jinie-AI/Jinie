# Jinie model training on Kaggle (free)

All three models are trained on free Kaggle hardware. No paid API is used anywhere in these
pipelines; the OpenAI key is never touched.

| Folder | Notebook | Hardware | Trial | Full run | Output → where it goes |
|---|---|---|---|---|---|
| `intake/` | `01_intake_kaggle.ipynb` | GPU T4 x2 | `N_SPECS=300, EPOCHS=1` (~20 min) | ~2.5–4 h | `intake_model.zip` → empty `models/intake/`, unzip there |
| `code/` | `02_code_data_kaggle.ipynb` | GPU T4 x2 | `TRIAL=True` (~20 min) | ~4–6 h | `code_dataset.jsonl` (stays on Kaggle, input to 03) |
| `code/` | `03_code_train_kaggle.ipynb` | GPU T4 x2 | `TRIAL=True` (~25 min) | ~7–11 h | `code_model.zip` → empty `models/code/`, unzip there |
| `layout/` | `04_layout_kaggle.ipynb` | **CPU** (Accelerator: None) | `TRIAL=True` (~10 min) | ~40–70 min | `layout_model.zip` → `layout.joblib` + `layout_metrics.json` into `models/` |

`common/llm_batch.py` is the shared local-LLM runner (vLLM → vLLM 0.6.6 for T4 → transformers fallback).

## Every notebook
1. kaggle.com → Create → New Notebook → File → **Import Notebook** → pick the `.ipynb`.
2. Right panel: set the Accelerator from the table, **Internet On**.
3. Run the **trial** setting with *Run All* and check it finishes.
4. Switch the config back, then **Save Version → Save & Run All (Commit)**. It runs on Kaggle's
   servers (you can turn your PC off). Results: notebook → Versions → Output tab.

## Extra setup for the code notebooks
- huggingface.co → open `bigcode/the-stack-dedup` → accept the terms.
- Create an HF **read** token → in notebook 02: Add-ons → Secrets → `HF_TOKEN` (attach it).
- Notebook 03: **Add Input → Notebooks →** your notebook 02. To resume a run that hit the time
  limit, also add notebook 03's previous version as input and run again.

## Disk space on the PC
The code model is ~3 GB (zip) + ~3 GB unzipped; intake ~0.7 GB. Free at least **8 GB** on C:
before downloading. Always **delete the old files in `models/intake/` and `models/code/` first**
(old DistilBERT/CodeT5 tokenizer files must not mix with the new ones).

## Checking the models in the app
- `python scripts/check-models.py` runs real inference with all three models.
- The backend's model status (`models.status()`, returned with project data) only reports a trained
  model when its weight files actually exist; otherwise it says which fallback is in use.

## Editing the pipelines
The notebooks are generated from the `.py` / `.mjs` files next to them. Edit those, then rebuild:
```
python training/kaggle/intake/build_intake_notebook.py
python training/kaggle/code/build_code_notebooks.py
python training/kaggle/layout/build_layout_notebook.py
```
