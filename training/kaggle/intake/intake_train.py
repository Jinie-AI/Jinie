"""Fine-tune DeBERTa-v3 for Jinie intake (multi-label) and export a backend-ready folder.

Output folder matches backend/modules/engine/models.py: model weights + tokenizer,
labels.json, thresholds.json (per-label), metrics.json.
"""
import argparse
import json
from pathlib import Path

import numpy as np
import torch
from datasets import Dataset
from sklearn.metrics import f1_score
from transformers import (AutoModelForSequenceClassification, AutoTokenizer, DataCollatorWithPadding,
                          EarlyStoppingCallback, Trainer, TrainingArguments, set_seed)

from intake_data import BUSINESSES, LABELS, PAGES, STYLES


def sigmoid(x):
    return 1 / (1 + np.exp(-np.clip(x, -30, 30)))


def encode_labels(rows):
    return np.array([[float(label in r["labels"]) for label in LABELS] for r in rows], dtype=np.float32)


def pick_category(probs, prefix, names):
    """Mirror of the backend rule: winner needs p>=0.5 and a 0.1 margin, else None."""
    idx = [LABELS.index(f"{prefix}:{n}") for n in names]
    out = []
    for row in probs:
        values = row[idx]
        order = np.argsort(values)[::-1]
        best, second = values[order[0]], values[order[1]]
        out.append(names[order[0]] if best >= .5 and best - second >= .1 else None)
    return out


def truth_category(rows, prefix):
    out = []
    for r in rows:
        hit = [label.split(":", 1)[1] for label in r["labels"] if label.startswith(prefix + ":")]
        out.append(hit[0] if hit else None)
    return out


class WeightedTrainer(Trainer):
    """BCE with per-label pos_weight. Business labels are ~8% positive each; plain BCE lets the model
    minimise loss by always answering 'no' for them (seen in the first run: business accuracy 7%)."""

    def __init__(self, *a, pos_weight=None, **kw):
        super().__init__(*a, **kw)
        self.pos_weight = pos_weight

    def compute_loss(self, model, inputs, return_outputs=False, **kwargs):
        labels = inputs.pop("labels")
        outputs = model(**inputs)
        loss = torch.nn.functional.binary_cross_entropy_with_logits(
            outputs.logits.float(), labels.float(), pos_weight=self.pos_weight.to(outputs.logits.device))
        return (loss, outputs) if return_outputs else loss


def positive_weights(y, cap=10.0):
    pos = y.sum(0)
    return torch.tensor(np.clip((len(y) - pos) / np.maximum(pos, 1), 1.0, cap), dtype=torch.float32)


def tune_thresholds(y, probs):
    grid = np.arange(.1, .91, .05)
    thresholds = {}
    for j, label in enumerate(LABELS):
        if y[:, j].sum() == 0:
            thresholds[label] = .5
            continue
        scores = [f1_score(y[:, j], probs[:, j] >= t, zero_division=0) for t in grid]
        thresholds[label] = round(float(grid[int(np.argmax(scores))]), 2)
    return thresholds


def evaluate(rows, probs, thresholds):
    y = encode_labels(rows)
    t = np.array([thresholds[label] for label in LABELS])
    pred = (probs >= t).astype(int)
    page_idx = [LABELS.index(f"page:{p}") for p in PAGES]
    business_pred, business_true = pick_category(probs, "business", BUSINESSES), truth_category(rows, "business")
    style_pred, style_true = pick_category(probs, "style", STYLES), truth_category(rows, "style")
    per_label = {label: round(float(f1_score(y[:, j], pred[:, j], zero_division=0)), 4)
                 for j, label in enumerate(LABELS) if y[:, j].sum() > 0}
    return {
        "records": len(rows),
        "micro_f1": round(float(f1_score(y, pred, average="micro", zero_division=0)), 4),
        "macro_f1": round(float(f1_score(y[:, y.sum(0) > 0], pred[:, y.sum(0) > 0], average="macro", zero_division=0)), 4),
        "business_accuracy": round(float(np.mean([a == b for a, b in zip(business_pred, business_true)])), 4),
        "style_accuracy": round(float(np.mean([a == b for a, b in zip(style_pred, style_true)])), 4),
        "pages_exact_match": round(float(np.mean((pred[:, page_idx] == y[:, page_idx]).all(1))), 4),
        "pages_micro_f1": round(float(f1_score(y[:, page_idx], pred[:, page_idx], average="micro", zero_division=0)), 4),
        "per_label_f1": per_label,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data", required=True, help="JSONL with text, labels, split")
    p.add_argument("--out", required=True)
    p.add_argument("--base", default="microsoft/deberta-v3-base")
    p.add_argument("--epochs", type=float, default=6)
    p.add_argument("--batch-size", type=int, default=16)
    p.add_argument("--lr", type=float, default=3e-5)
    p.add_argument("--max-length", type=int, default=256)
    p.add_argument("--extra-test", action="append", default=[], help="name=path.jsonl with text+labels")
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()

    set_seed(args.seed)
    rows = [json.loads(line) for line in Path(args.data).read_text(encoding="utf-8").splitlines() if line.strip()]
    splits = {s: [r for r in rows if r["split"] == s] for s in ("train", "validation", "test")}
    print({s: len(v) for s, v in splits.items()})

    tok = AutoTokenizer.from_pretrained(args.base)
    model = AutoModelForSequenceClassification.from_pretrained(
        args.base, num_labels=len(LABELS), problem_type="multi_label_classification",
        id2label=dict(enumerate(LABELS)), label2id={label: i for i, label in enumerate(LABELS)})

    def to_dataset(items):
        data = Dataset.from_dict({"text": [r["text"] for r in items], "labels": encode_labels(items).tolist()})
        return data.map(lambda b: tok(b["text"], truncation=True, max_length=args.max_length),
                        batched=True, remove_columns=["text"])

    train_ds, val_ds = to_dataset(splits["train"]), to_dataset(splits["validation"])

    val_rows = splits["validation"]

    def metrics(pred):
        logits, y = pred
        probs = sigmoid(logits)
        business = np.mean([a == b for a, b in zip(pick_category(probs, "business", BUSINESSES),
                                                   truth_category(val_rows, "business"))])
        macro = f1_score(y, probs >= .5, average="macro", zero_division=0)
        # Model selection rewards the hardest head (business) as much as overall macro-F1.
        return {"macro_f1": macro, "micro_f1": f1_score(y, probs >= .5, average="micro", zero_division=0),
                "business_accuracy": business, "selection": (macro + business) / 2}

    pos_weight = positive_weights(encode_labels(splits["train"]))
    print("pos_weight:", {l: round(float(w), 1) for l, w in zip(LABELS, pos_weight)})
    trainer = WeightedTrainer(
        pos_weight=pos_weight,
        model=model,
        args=TrainingArguments(
            output_dir=str(Path(args.out).parent / "intake_checkpoints"), learning_rate=args.lr,
            per_device_train_batch_size=args.batch_size, per_device_eval_batch_size=64,
            num_train_epochs=args.epochs, warmup_ratio=.06, weight_decay=.01, max_grad_norm=1.0,
            eval_strategy="epoch", save_strategy="epoch", load_best_model_at_end=True,
            metric_for_best_model="selection", save_total_limit=2, fp16=torch.cuda.is_available(),
            logging_steps=100, report_to="none", seed=args.seed),
        train_dataset=train_ds, eval_dataset=val_ds, processing_class=tok,
        data_collator=DataCollatorWithPadding(tok), compute_metrics=metrics,
        callbacks=[EarlyStoppingCallback(early_stopping_patience=2)])
    trainer.train()

    def predict(items):
        return sigmoid(trainer.predict(to_dataset(items)).predictions)

    val_probs = predict(splits["validation"])
    thresholds = tune_thresholds(encode_labels(splits["validation"]), val_probs)
    report = {"base_model": args.base, "language": "en", "train_records": len(splits["train"]),
              "validation": evaluate(splits["validation"], val_probs, thresholds),
              "test_unseen_niches": evaluate(splits["test"], predict(splits["test"]), thresholds),
              "provenance": "LLM-generated (Qwen2.5-7B-Instruct) from sampled label specs, judge-filtered"}
    for item in args.extra_test:
        name, path = item.split("=", 1)
        extra = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
        report[f"test_{name}"] = evaluate(extra, predict(extra), thresholds)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    trainer.save_model(str(out))
    tok.save_pretrained(str(out))
    (out / "labels.json").write_text(json.dumps(LABELS, indent=2))
    (out / "thresholds.json").write_text(json.dumps({"default": .5, **thresholds}, indent=2))
    (out / "metrics.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({k: {m: v for m, v in val.items() if m != "per_label_f1"} if isinstance(val, dict) else val
                      for k, val in report.items()}, indent=2))
    if report["validation"]["business_accuracy"] < .6:
        print("\n!!! WARNING: business accuracy is still low - send this output before using the model !!!")


if __name__ == "__main__":
    main()
