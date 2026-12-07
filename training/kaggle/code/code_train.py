"""LoRA fine-tune Qwen2.5-Coder on (description -> React Native component) pairs.

Train (multi-GPU via torchrun, single GPU also works):
    torchrun --nproc_per_node 2 code_train.py train --data code_dataset.jsonl --out run
Merge LoRA into the base model and export a backend-ready folder:
    python code_train.py merge --out run --export code_model

Loss is computed on the assistant (code) tokens only. A time guard saves a checkpoint and stops
before Kaggle's 12h limit; --resume-dir continues from the newest checkpoint of a previous run.
"""
import argparse
import json
import math
import os
import time
from pathlib import Path

import torch
from transformers import (AutoModelForCausalLM, AutoTokenizer, Trainer, TrainerCallback, TrainingArguments,
                          set_seed)

from code_data import SYSTEM_PROMPT


def chat(tok, description, code=None):
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": description}]
    prompt = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    if code is None:
        return prompt
    full = tok.apply_chat_template(messages + [{"role": "assistant", "content": code}], tokenize=False)
    assert full.startswith(prompt), "chat template is not prefix-stable"
    return prompt, full


class Examples(torch.utils.data.Dataset):
    def __init__(self, rows, tok, max_len):
        self.items, self.lengths, dropped = [], [], 0
        for row in rows:
            prompt, full = chat(tok, row["description"], row["code"])
            p_ids = tok(prompt, add_special_tokens=False)["input_ids"]
            f_ids = tok(full, add_special_tokens=False)["input_ids"]
            if len(f_ids) > max_len:
                dropped += 1
                continue
            labels = [-100] * len(p_ids) + f_ids[len(p_ids):]
            self.items.append((f_ids, labels))
            self.lengths.append(len(f_ids))
        self.dropped = dropped

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        ids, labels = self.items[i]
        return {"input_ids": ids, "labels": labels}


def collate(pad_id):
    def fn(batch):
        width = max(len(b["input_ids"]) for b in batch)
        ids = torch.full((len(batch), width), pad_id, dtype=torch.long)
        labels = torch.full((len(batch), width), -100, dtype=torch.long)
        mask = torch.zeros((len(batch), width), dtype=torch.long)
        for i, b in enumerate(batch):
            n = len(b["input_ids"])
            ids[i, :n] = torch.tensor(b["input_ids"])
            labels[i, :n] = torch.tensor(b["labels"])
            mask[i, :n] = 1
        return {"input_ids": ids, "labels": labels, "attention_mask": mask}
    return fn


class TimeGuard(TrainerCallback):
    def __init__(self, hours):
        self.deadline = time.time() + hours * 3600

    def on_step_end(self, args, state, control, **kwargs):
        if time.time() > self.deadline:
            print(f"Time limit reached at step {state.global_step}; saving and stopping.", flush=True)
            control.should_save = True
            control.should_training_stop = True
        return control


def latest_checkpoint(folder):
    if not folder or not Path(folder).exists():
        return None
    ckpts = sorted(Path(folder).rglob("checkpoint-*"), key=lambda p: int(p.name.split("-")[-1]))
    return str(ckpts[-1]) if ckpts else None


def train(args):
    from peft import LoraConfig, get_peft_model

    set_seed(args.seed)
    rows = [json.loads(line) for line in Path(args.data).read_text(encoding="utf-8").splitlines() if line.strip()]
    if args.limit:
        rows = rows[: args.limit]
    tok = AutoTokenizer.from_pretrained(args.base)
    train_ds = Examples([r for r in rows if r["split"] == "train"], tok, args.max_len)
    val_rows = [r for r in rows if r["split"] == "validation"][: args.val_size]
    val_ds = Examples(val_rows, tok, args.max_len)
    if int(os.environ.get("LOCAL_RANK", 0)) == 0:
        print(f"train={len(train_ds)} (dropped {train_ds.dropped} > {args.max_len} tokens) val={len(val_ds)}", flush=True)

    # fp32 master weights + fp16 autocast: stable on T4 (no bf16) for Qwen.
    model = AutoModelForCausalLM.from_pretrained(args.base, torch_dtype=torch.float32, attn_implementation="sdpa")
    if not args.no_grad_ckpt:  # saves GPU memory; a CPU run with short sequences is faster without it
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        model.enable_input_require_grads()
    model.config.use_cache = False
    model = get_peft_model(model, LoraConfig(
        r=args.lora_r, lora_alpha=args.lora_r * 2, lora_dropout=.05, bias="none", task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))
    if int(os.environ.get("LOCAL_RANK", 0)) == 0:
        model.print_trainable_parameters()

    world = int(os.environ.get("WORLD_SIZE", 1))
    steps_per_epoch = math.ceil(len(train_ds) / (args.batch_size * args.grad_accum * world))
    run = Path(args.out)
    trainer = Trainer(
        model=model,
        args=TrainingArguments(
            output_dir=str(run / "checkpoints"), num_train_epochs=args.epochs, learning_rate=args.lr,
            per_device_train_batch_size=args.batch_size, per_device_eval_batch_size=args.batch_size,
            gradient_accumulation_steps=args.grad_accum, lr_scheduler_type="cosine", warmup_ratio=.03,
            weight_decay=0.0, max_grad_norm=1.0, fp16=torch.cuda.is_available(), logging_steps=10,
            eval_strategy="steps", eval_steps=max(50, steps_per_epoch // 4), save_strategy="steps",
            save_steps=max(50, steps_per_epoch // 8), save_total_limit=2, group_by_length=True,
            ddp_find_unused_parameters=False, dataloader_num_workers=args.workers,
            remove_unused_columns=False, report_to="none", seed=args.seed),
        train_dataset=train_ds, eval_dataset=val_ds, data_collator=collate(tok.pad_token_id),
        callbacks=[TimeGuard(args.max_hours)])
    # group_by_length: LengthGroupedSampler reads len(item["input_ids"]) from each example.
    resume = latest_checkpoint(args.resume_dir) or latest_checkpoint(run / "checkpoints")
    if resume:
        print("Resuming from", resume, flush=True)
    trainer.train(resume_from_checkpoint=resume)
    if trainer.is_world_process_zero():
        trainer.save_model(str(run / "adapter"))
        tok.save_pretrained(str(run / "adapter"))
        history = [h for h in trainer.state.log_history if "loss" in h or "eval_loss" in h]
        (run / "train_history.json").write_text(json.dumps(history, indent=1))
        done = trainer.state.global_step >= trainer.state.max_steps
        (run / "train_status.json").write_text(json.dumps({
            "finished": done, "global_step": trainer.state.global_step, "max_steps": trainer.state.max_steps,
            "train_examples": len(train_ds), "base_model": args.base}, indent=1))
        print("Training finished" if done else "Stopped early by time guard; rerun with --resume-dir", flush=True)


def merge(args):
    from peft import PeftModel

    run, export = Path(args.out), Path(args.export)
    status = json.loads((run / "train_status.json").read_text())
    tok = AutoTokenizer.from_pretrained(run / "adapter")
    base = AutoModelForCausalLM.from_pretrained(status["base_model"], torch_dtype=torch.float16)
    model = PeftModel.from_pretrained(base, run / "adapter").merge_and_unload()
    model.generation_config.do_sample = False
    for attr in ("temperature", "top_p", "top_k"):
        setattr(model.generation_config, attr, None)
    model.save_pretrained(export, safe_serialization=True, max_shard_size="5GB")
    tok.save_pretrained(export)
    (export / "jinie_prompt.json").write_text(json.dumps({"system": SYSTEM_PROMPT, "format": "chat"}, indent=1))
    print("Exported", export, flush=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["train", "merge"])
    p.add_argument("--data")
    p.add_argument("--out", required=True)
    p.add_argument("--export")
    p.add_argument("--base", default="Qwen/Qwen2.5-Coder-1.5B-Instruct")
    p.add_argument("--epochs", type=float, default=2)
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--batch-size", type=int, default=2)
    p.add_argument("--grad-accum", type=int, default=8)
    p.add_argument("--max-len", type=int, default=2048)
    p.add_argument("--lora-r", type=int, default=16)
    p.add_argument("--val-size", type=int, default=400)
    p.add_argument("--max-hours", type=float, default=10.0)
    p.add_argument("--resume-dir")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--no-grad-ckpt", action="store_true")
    args = p.parse_args()
    (train if args.mode == "train" else merge)(args)


if __name__ == "__main__":
    main()
