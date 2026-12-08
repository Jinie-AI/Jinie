"""ProductCard contract pass rate: how often the model's card passes scripts/validate-product-card.mjs.

Prompts: the compiler's own prompt plus held-out paraphrases never used in training. Each prompt is decoded
greedily once and sampled (temperature 0.7) --samples times.

    python training/local/contract_eval.py --model D:/Jinie-models/code --prompts D:/Jinie-models/data/contract_eval_prompts.json \
        --out D:/Jinie-models/eval/contract_before.json
"""
import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "training/kaggle/code"))


def check(code):
    with tempfile.NamedTemporaryFile("w", suffix=".jsx", delete=False, encoding="utf-8") as f:
        f.write(code)
    try:
        r = subprocess.run(["node", str(ROOT / "scripts/validate-product-card.mjs"), f.name],
                           capture_output=True, text=True, timeout=30)
        try:
            return json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"passed": False, "error": (r.stderr or r.stdout)[-200:]}
    finally:
        Path(f.name).unlink(missing_ok=True)


def main():
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    from code_eval import extract_code
    from code_train import chat

    p = argparse.ArgumentParser()
    p.add_argument("--model", required=True)
    p.add_argument("--prompts", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--samples", type=int, default=2)
    p.add_argument("--max-new-tokens", type=int, default=1000)
    p.add_argument("--repetition-penalty", type=float, default=1.0)
    args = p.parse_args()
    prompts = json.loads(Path(args.prompts).read_text(encoding="utf-8"))
    jobs = [("compiler", prompts["compiler"])] + [(f"held_out_{i}", t) for i, t in enumerate(prompts["held_out"])]

    tok = AutoTokenizer.from_pretrained(args.model)
    tok.padding_side = "left"
    model = AutoModelForCausalLM.from_pretrained(args.model, torch_dtype=torch.float32).eval()
    torch.manual_seed(0)
    results = []
    for mode in ["greedy"] + ["sample"] * args.samples:
        t0 = time.time()
        enc = tok([chat(tok, text) for _, text in jobs], return_tensors="pt", padding=True)
        kwargs = {"do_sample": False} if mode == "greedy" else {"do_sample": True, "temperature": 0.7, "top_p": 0.95}
        with torch.inference_mode():
            out = model.generate(**enc, max_new_tokens=args.max_new_tokens, pad_token_id=tok.pad_token_id,
                                 repetition_penalty=args.repetition_penalty, **kwargs)
        texts = tok.batch_decode(out[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)
        for (name, text), gen in zip(jobs, texts):
            code = extract_code(gen)
            verdict = check(code)
            results.append({"prompt": name, "mode": mode, "passed": verdict.get("passed", False),
                            "error": verdict.get("error"), "code": code})
        print(f"{mode}: {sum(r['passed'] for r in results[-len(jobs):])}/{len(jobs)} passed  {time.time() - t0:.0f}s",
              flush=True)

    def rate(rs):
        return {"passed": sum(r["passed"] for r in rs), "total": len(rs)}

    summary = {"model": args.model, "all": rate(results),
               "compiler_prompt_greedy": rate([r for r in results if r["prompt"] == "compiler" and r["mode"] == "greedy"]),
               "held_out": rate([r for r in results if r["prompt"] != "compiler"]),
               "failure_reasons": {}}
    for r in results:
        if not r["passed"]:
            summary["failure_reasons"][r["error"]] = summary["failure_reasons"].get(r["error"], 0) + 1
    Path(args.out).write_text(json.dumps({"summary": summary, "results": results}, indent=1, ensure_ascii=False),
                              encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
