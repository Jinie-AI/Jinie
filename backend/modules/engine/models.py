"""Optional local checkpoints. Never download weights during an API request."""

import json
import os
from functools import lru_cache, wraps
from pathlib import Path
from threading import RLock

from modules.engine.domain import FEATURES, PAGES, ROOT, extract
from modules.utilities.performance import memoized

MODEL_DIR = ROOT / "models"
INTAKE_DIR = MODEL_DIR / "intake"
# The code checkpoint is ~1 GB; JINIE_CODE_DIR lets it live on another drive (default: models/code).
CODE_DIR = Path(os.environ["JINIE_CODE_DIR"]) if os.getenv("JINIE_CODE_DIR") else MODEL_DIR / "code"
LAYOUT_PATH = MODEL_DIR / "layout.joblib"
INTAKE_LOCK = RLock()
CODE_LOCK = RLock()
# Hugging Face loading is not thread-safe: two from_pretrained calls at once (e.g. the startup warmup loading the
# intake model while a build loads the code model) fail with "Tensor ... not on the expected device meta".
# Loads take turns; inference afterwards runs in parallel under the per-model locks.
LOAD_LOCK = RLock()


def _load_once(fn):
    cached = lru_cache(maxsize=1)(fn)

    @wraps(fn)
    def wrapped():
        with LOAD_LOCK:
            return cached()

    wrapped.cache_clear = cached.cache_clear
    return wrapped
# The prompt the compiler uses for the product card; warmed in the background so builds are instant.
PRODUCT_CARD_PROMPT = (
    "Generate a React Native ProductCard with product, primary, dark, onOpen, onAdd props. Export default ProductCard."
)


def has_weights(folder):
    """A checkpoint counts only when its weight files exist, not just its config."""
    return (folder / "config.json").exists() and (
        any(folder.glob("*.safetensors")) or (folder / "pytorch_model.bin").exists()
    )


def _json(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def code_architecture():
    archs = (_json(CODE_DIR / "config.json", {}) or {}).get("architectures") or [""]
    return "causal" if archs[0].endswith("ForCausalLM") else "seq2seq"


def warmup():
    """Load intake + layout ahead of use; optionally pre-generate the product-card candidate."""
    import logging
    import os

    for name, ready, loader, lock in (
        ("intake", has_weights(INTAKE_DIR), intake_model, INTAKE_LOCK),
        ("layout", LAYOUT_PATH.exists(), layout_model, INTAKE_LOCK),
    ):
        if ready:
            try:
                with lock:
                    loader()
            except Exception as exc:
                logging.getLogger(__name__).warning("%s warmup unavailable: %s", name, type(exc).__name__)
    if has_weights(CODE_DIR) and os.getenv("JINIE_WARM_CODE", "1") == "1":
        try:
            code_candidate(PRODUCT_CARD_PROMPT)
        except Exception as exc:
            logging.getLogger(__name__).warning("code warmup unavailable: %s: %s", type(exc).__name__, str(exc)[:300])


def intake_name():
    base = (_json(INTAKE_DIR / "metrics.json", {}) or {}).get("base_model", "")
    return "DeBERTa-v3" if "deberta" in base.lower() else "DistilBERT"


def layout_source():
    provenance = str((_json(MODEL_DIR / "layout_metrics.json", {}) or {}).get("provenance", ""))
    return "RICO-trained Random Forest" if "RICO" in provenance else "synthetic-trained Random Forest"


def status():
    if has_weights(CODE_DIR):
        code = ("Qwen2.5-Coder fine-tuned (LoRA) + validation" if code_architecture() == "causal"
                else "CodeT5 candidate + validation")
    else:
        code = "Template fallback (weights missing)"
    return {
        "intake": f"{intake_name()} (trained checkpoint)" if has_weights(INTAKE_DIR) else "Rules fallback (weights missing)",
        "layout": ("Random Forest (trained on RICO real app screens)" if layout_source().startswith("RICO")
                   else "Random Forest (synthetic bootstrap data)")
        if LAYOUT_PATH.exists() else "Rules fallback (checkpoint unavailable)",
        "code": code,
        "rag": "LocalComponentRAG (TF-IDF + Cosine Similarity over React Native UI Catalog)",
    }


@_load_once
def intake_model():
    import torch

    torch.set_num_threads(min(torch.get_num_threads(), 4))
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    path = MODEL_DIR / "intake"
    return AutoTokenizer.from_pretrained(
        path, local_files_only=True
    ), AutoModelForSequenceClassification.from_pretrained(path, local_files_only=True)


@memoized(maxsize=64)
# Transformer intake (DeBERTa-v3): classifies business, style, screens and features; explicit prompt rules reconcile the screen selection.
def intake(prompt):
    baseline = extract(prompt)
    if not has_weights(INTAKE_DIR):
        return baseline
    try:
        import torch

        with INTAKE_LOCK, torch.inference_mode():
            tok, model = intake_model()
            model.eval()
            # Overlapping windows retain requirements near the end of long briefs.
            encoded = tok(prompt, return_tensors="pt", truncation=True,
                          max_length=256, stride=48, padding=True,
                          return_overflowing_tokens=True)
            encoded.pop("overflow_to_sample_mapping", None)
            windows = []
            for start in range(0, encoded["input_ids"].shape[0], 4):
                batch = {key: value[start:start + 4] for key, value in encoded.items()}
                windows.append(torch.sigmoid(model(**batch).logits))
            predictions = torch.cat(windows)
            probs = predictions.amax(dim=0).tolist()
            category_probs = predictions.mean(dim=0).tolist()
        labels = json.loads(
            (MODEL_DIR / "intake/labels.json").read_text(encoding="utf-8")
        )
        threshold = (
            json.loads(
                (MODEL_DIR / "intake/thresholds.json").read_text(encoding="utf-8")
            )
            if (MODEL_DIR / "intake/thresholds.json").exists()
            else {"default": 0.5}
        )
        pairs = dict(zip(labels, probs))
        category_pairs = dict(zip(labels, category_probs))
        for kind, key in [("business", "business"), ("style", "style")]:
            candidates = {
                k.split(":")[1]: v for k, v in category_pairs.items() if k.startswith(kind + ":")
            }
            if candidates:
                ranked = sorted(candidates, key=candidates.get, reverse=True)
                winner = ranked[0]
                margin = candidates[winner] - (candidates[ranked[1]] if len(ranked) > 1 else 0)
                if candidates[winner] >= 0.5 and margin >= 0.1:
                    baseline[key] = winner
        selected = [
            k
            for k, v in pairs.items()
            if v >= threshold.get(k, threshold.get("default", 0.5))
        ]
        # Every Jinie app keeps its catalogue flow (home, products, detail) unless the brief explicitly
        # excludes a screen; the rule baseline already honours those exclusions.
        core = [p for p in ("home", "products", "detail") if p in baseline["pages"]]
        baseline["pages"] = [p for p in PAGES if "page:" + p in selected or p in core] or [
            "home",
            "products",
            "detail",
        ]
        if "checkout" in baseline["pages"] and "cart" not in baseline["pages"]:
            baseline["pages"].append("cart")
        baseline["features"] = [f for f in FEATURES if "feature:" + f in selected]
        baseline.update(source=intake_name(), confidence=round(max(probs), 3))
    except Exception as exc:
        baseline["warnings"].append(
            f"Intake checkpoint could not run; using rules: {type(exc).__name__}"
        )
    from modules.component_generator.screen_contract import normalize_pages, with_home

    baseline["pages"] = with_home(normalize_pages(baseline["pages"], prompt), prompt)
    baseline["features"] = ["catalog"] + [p for p in baseline["pages"] if p in FEATURES]
    return baseline


@lru_cache(maxsize=1)
def layout_model():
    import joblib

    return joblib.load(
        MODEL_DIR / "layout.joblib"
    )  # trusted project-owned checkpoint only


@memoized(maxsize=128)
# Random Forest layout recommendation: ranks layouts from business/page/style inputs; rules are used if inference is unavailable.
def recommend(business, page, style):
    if (MODEL_DIR / "layout.joblib").exists():
        try:
            model = layout_model()
            probs = model.predict_proba(
                [
                    {
                        "business": business,
                        "page": page,
                        "style": style,
                        "density": "comfortable",
                    }
                ]
            )[0]
            return [
                {
                    "id": str(model.classes_[i]),
                    "score": round(float(probs[i]), 3),
                    "source": layout_source(),
                }
                for i in probs.argsort()[::-1][:3]
            ]
        except Exception:
            pass
    first = {"minimal": "grid", "luxury": "editorial", "playful": "cards"}.get(style, "grid")
    return [
        {"id": x, "score": None, "source": "rules"}
        for x in [first] + [v for v in ["grid", "editorial", "cards"] if v != first]
    ]


@_load_once
def code_model():
    import os

    import torch
    from transformers import AutoModelForCausalLM, AutoModelForSeq2SeqLM, AutoTokenizer

    torch.set_num_threads(min(torch.get_num_threads(), int(os.getenv("JINIE_CODE_THREADS", "6"))))
    tok = AutoTokenizer.from_pretrained(CODE_DIR, local_files_only=True)
    if code_architecture() == "causal":
        # float32 on CPU: CPUs without native bf16 run float32 fastest. GPU uses float16.
        cuda = torch.cuda.is_available()
        model = AutoModelForCausalLM.from_pretrained(
            CODE_DIR, local_files_only=True, torch_dtype=torch.float16 if cuda else torch.float32
        )
        if cuda:
            model = model.to("cuda")
    else:
        model = AutoModelForSeq2SeqLM.from_pretrained(CODE_DIR, local_files_only=True)
    return tok, model.eval()


def _extract_code(text):
    import re

    match = re.search(r"```(?:jsx|javascript|js|tsx)?\s*\n(.*?)```", text, re.S)
    return (match.group(1) if match else text).strip()


@memoized(maxsize=8, ttl=86400)
# Code model candidate: proposes component code for validation; the compiler preserves the accepted working component.
def code_candidate(description, attempt=0):
    """attempt 0 decodes greedily (cached by warmup); retries sample with a fixed seed per attempt."""
    if not has_weights(CODE_DIR):
        return None
    import os

    import torch

    max_seconds = float(os.getenv("JINIE_CODE_MAX_SECONDS", "180"))
    with CODE_LOCK, torch.inference_mode():
        tok, model = code_model()
        if code_architecture() == "causal":
            system = (_json(CODE_DIR / "jinie_prompt.json", {}) or {}).get("system")
            messages = ([{"role": "system", "content": system}] if system else []) + [
                {"role": "user", "content": description}]
            prompt = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
            encoded = tok(prompt, return_tensors="pt").to(model.device)
            decoding = {"do_sample": False}
            if attempt:
                torch.manual_seed(attempt)
                decoding = {"do_sample": True, "temperature": 0.7, "top_p": 0.95}
            output = model.generate(**encoded, max_new_tokens=1024, repetition_penalty=1.05,
                                    max_time=max_seconds, pad_token_id=tok.pad_token_id, **decoding)
            return _extract_code(tok.decode(output[0, encoded["input_ids"].shape[1]:], skip_special_tokens=True))
        output = model.generate(
            **tok(description, return_tensors="pt", truncation=True, max_length=256),
            max_new_tokens=1024, num_beams=4, max_time=25,
        )
    return tok.decode(output[0], skip_special_tokens=True)
