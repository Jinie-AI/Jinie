"""Resumable batch chat-completion with a local open model (free, no API).

Input JSONL rows:  {"id", "system", "user", "temperature", "max_tokens"}
Output JSONL rows: {"id", "text"}  (appended as it goes; rerunning skips finished ids)

Engines: vllm (fast, multi-GPU) or hf (plain transformers fallback).
"""
import argparse
import json
import os
import time
from pathlib import Path


def load_jobs(path, done):
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if r["id"] not in done]


def finished_ids(path):
    if not Path(path).exists():
        return set()
    done = set()
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            done.add(json.loads(line)["id"])
        except (json.JSONDecodeError, KeyError):
            pass  # a partially written last line from an interrupted run
    return done


def messages(row):
    return [{"role": "system", "content": row["system"]}, {"role": "user", "content": row["user"]}]


def run_vllm(args, jobs, write):
    import torch
    from vllm import LLM, SamplingParams

    llm = LLM(model=args.model, tensor_parallel_size=max(1, torch.cuda.device_count()), dtype="half",
              max_model_len=args.max_model_len, gpu_memory_utilization=0.90, seed=args.seed)
    tok = llm.get_tokenizer()
    for start in range(0, len(jobs), args.chunk):
        chunk = jobs[start:start + args.chunk]
        prompts = [tok.apply_chat_template(messages(r), tokenize=False, add_generation_prompt=True) for r in chunk]
        params = [SamplingParams(temperature=r["temperature"], top_p=.95 if r["temperature"] > 0 else 1.0,
                                 max_tokens=r["max_tokens"], seed=args.seed + start + i) for i, r in enumerate(chunk)]
        t0 = time.time()
        outputs = llm.generate(prompts, params)
        write([(r["id"], o.outputs[0].text) for r, o in zip(chunk, outputs)])
        tokens = sum(len(o.outputs[0].token_ids) for o in outputs)
        print(f"[vllm] {start + len(chunk)}/{len(jobs)}  {tokens / (time.time() - t0):.0f} tok/s", flush=True)


def run_hf(args, jobs, write):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(args.model)
    tok.padding_side = "left"
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    model = AutoModelForCausalLM.from_pretrained(
        args.model, torch_dtype=torch.float16 if torch.cuda.is_available() else torch.float32,
        device_map="auto" if torch.cuda.is_available() else None)
    model.eval()
    torch.manual_seed(args.seed)
    for start in range(0, len(jobs), args.hf_batch):
        chunk = jobs[start:start + args.hf_batch]
        prompts = [tok.apply_chat_template(messages(r), tokenize=False, add_generation_prompt=True) for r in chunk]
        enc = tok(prompts, return_tensors="pt", padding=True).to(model.device)
        temperature = chunk[0]["temperature"]
        t0 = time.time()
        with torch.inference_mode():
            out = model.generate(**enc, max_new_tokens=max(r["max_tokens"] for r in chunk),
                                 do_sample=temperature > 0, temperature=temperature or None,
                                 top_p=.95 if temperature > 0 else None, pad_token_id=tok.pad_token_id)
        texts = tok.batch_decode(out[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)
        write(list(zip([r["id"] for r in chunk], texts)))
        print(f"[hf] {start + len(chunk)}/{len(jobs)}  {time.time() - t0:.1f}s/batch", flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--jobs", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--model", default="Qwen/Qwen2.5-7B-Instruct")
    p.add_argument("--engine", choices=["vllm", "hf"], default="vllm")
    p.add_argument("--chunk", type=int, default=2000)
    p.add_argument("--hf-batch", type=int, default=24)
    p.add_argument("--max-model-len", type=int, default=2048)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()

    jobs = load_jobs(args.jobs, finished_ids(args.out))
    if args.limit:
        jobs = jobs[:args.limit]
    print(f"{len(jobs)} jobs remaining -> {args.out} ({args.engine}, {args.model})", flush=True)
    if not jobs:
        return

    def write(pairs):
        with open(args.out, "a", encoding="utf-8") as f:
            for job_id, text in pairs:
                f.write(json.dumps({"id": job_id, "text": text}, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())

    (run_vllm if args.engine == "vllm" else run_hf)(args, jobs, write)


if __name__ == "__main__":
    main()
