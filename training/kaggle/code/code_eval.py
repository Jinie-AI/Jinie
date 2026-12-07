"""Generate components for held-out descriptions and score them.

    python code_eval.py --model code_model --data code_dataset.jsonl --out preds_finetuned.jsonl --n 300
Then: node rn_validate.mjs preds_finetuned.jsonl preds_finetuned.checked.jsonl
and   python code_eval.py --score preds_finetuned.jsonl preds_finetuned.checked.jsonl
"""
import argparse
import json
import re
import time
from pathlib import Path

FENCE = re.compile(r"```(?:jsx|javascript|js|tsx|typescript)?\s*\n(.*?)```", re.S)


def extract_code(text):
    match = FENCE.search(text)
    return (match.group(1) if match else text).strip()


def generate(args):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    from code_train import chat

    rows = [json.loads(line) for line in Path(args.data).read_text(encoding="utf-8").splitlines() if line.strip()]
    test = [r for r in rows if r["split"] == "test"]
    # Balanced: up to half Jinie components, the rest real-world components.
    jinie = [r for r in test if r["source"] == "jinie"][: args.n // 2]
    other = [r for r in test if r["source"] != "jinie"][: args.n - len(jinie)]
    test = jinie + other
    tok = AutoTokenizer.from_pretrained(args.model)
    tok.padding_side = "left"
    cuda = torch.cuda.is_available()  # CPUs run float32 (no fast float16 kernels)
    model = AutoModelForCausalLM.from_pretrained(args.model, torch_dtype=torch.float16 if cuda else torch.float32,
                                                 device_map={"": 0} if cuda else None).eval()
    with open(args.out, "w", encoding="utf-8") as f:
        for start in range(0, len(test), args.batch):
            chunk = test[start:start + args.batch]
            enc = tok([chat(tok, r["description"]) for r in chunk], return_tensors="pt", padding=True).to(model.device)
            t0 = time.time()
            with torch.inference_mode():
                out = model.generate(**enc, max_new_tokens=args.max_new_tokens, do_sample=False,
                                     pad_token_id=tok.pad_token_id, repetition_penalty=1.05)
            texts = tok.batch_decode(out[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)
            for r, text in zip(chunk, texts):
                f.write(json.dumps({"id": r["id"], "source": r["source"], "description": r["description"],
                                    "reference": r["code"], "code": extract_code(text), "ext": "jsx"}) + "\n")
            print(f"{start + len(chunk)}/{len(test)}  {time.time() - t0:.0f}s", flush=True)


def score(pred_path, checked_path):
    from sacrebleu.metrics import CHRF

    preds = {json.loads(l)["id"]: json.loads(l) for l in Path(pred_path).read_text(encoding="utf-8").splitlines() if l.strip()}
    checked = {json.loads(l)["id"]: json.loads(l) for l in Path(checked_path).read_text(encoding="utf-8").splitlines() if l.strip()}
    chrf = CHRF()
    result = {}
    for group in ("all", "jinie", "the-stack-dedup", "github"):
        ids = [i for i, p in preds.items() if group == "all" or p["source"] == group]
        if not ids:
            continue
        valid = [checked[i]["ok"] for i in ids]
        errors = {}
        for i in ids:
            if not checked[i]["ok"]:
                key = checked[i]["error"].split(":")[0][:40]
                errors[key] = errors.get(key, 0) + 1
        result[group] = {
            "n": len(ids),
            "valid_rate": round(sum(valid) / len(ids), 4),
            "chrF_vs_reference": round(chrf.corpus_score([preds[i]["code"] for i in ids],
                                                         [[preds[i]["reference"] for i in ids]]).score, 2),
            "avg_lines": round(sum(preds[i]["code"].count("\n") + 1 for i in ids) / len(ids), 1),
            "failure_reasons": errors,
        }
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model")
    p.add_argument("--data")
    p.add_argument("--out")
    p.add_argument("--n", type=int, default=300)
    p.add_argument("--batch", type=int, default=8)
    p.add_argument("--max-new-tokens", type=int, default=1200)
    p.add_argument("--score", nargs=2, metavar=("PREDS", "CHECKED"))
    args = p.parse_args()
    if args.score:
        print(json.dumps(score(*args.score), indent=1))
    else:
        generate(args)


if __name__ == "__main__":
    main()
