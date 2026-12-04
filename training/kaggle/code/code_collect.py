"""Collect React Native component files from bigcode/the-stack-dedup (permissive licences only).

The dataset is gated: accept its terms on huggingface.co and provide HF_TOKEN.
Shards are downloaded one at a time (next one prefetched) and deleted after filtering.

    python code_collect.py --out candidates.jsonl --target 60000 --plan jsx:7,typescript:25,javascript:80
"""
import argparse
import json
import os
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pyarrow.parquet as pq
from huggingface_hub import HfApi, hf_hub_download

from code_data import component_name, content_key, prefilter

REPO = "bigcode/the-stack-dedup"
WANTED = ["content", "ext", "max_stars_repo_path", "max_stars_repo_name", "max_stars_count",
          "avg_line_length", "max_line_length", "alphanum_fraction"]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--target", type=int, default=60000)
    p.add_argument("--plan", default="jsx:7,typescript:25,javascript:80", help="folder:max_shards,...")
    p.add_argument("--per-repo", type=int, default=40)
    p.add_argument("--tmp", default="/kaggle/tmp/stack")
    args = p.parse_args()

    token = os.environ.get("HF_TOKEN")
    api = HfApi(token=token)
    files = api.list_repo_files(REPO, repo_type="dataset")
    plan = []
    for item in args.plan.split(","):
        folder, limit = item.split(":")
        shard_files = sorted(f for f in files if f.startswith(f"data/{folder}/") and f.endswith(".parquet"))
        plan += shard_files[: int(limit)]
    print(f"{len(plan)} shards planned", flush=True)
    if not plan:
        raise SystemExit("No shards matched the plan (did you accept the dataset terms?)")

    seen, per_repo, reasons = set(), Counter(), Counter()
    kept = 0
    out = open(args.out, "w", encoding="utf-8")
    Path(args.tmp).mkdir(parents=True, exist_ok=True)

    def fetch(name):
        return hf_hub_download(REPO, name, repo_type="dataset", token=token, local_dir=args.tmp)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(fetch, plan[0])] if plan else []
        for i, name in enumerate(plan):
            if i + 1 < len(plan):
                futures.append(pool.submit(fetch, plan[i + 1]))
            t0 = time.time()
            path = futures[i].result()
            pf = pq.ParquetFile(path)
            cols = [c for c in WANTED if c in pf.schema_arrow.names]
            for batch in pf.iter_batches(columns=cols, batch_size=20000):
                data = batch.to_pydict()
                for j, content in enumerate(data["content"]):
                    if not content or "react-native" not in content:
                        reasons["not_rn"] += 1
                        continue
                    get = lambda c: data[c][j] if c in data else None  # noqa: E731
                    ext = (get("ext") or "").lstrip(".").lower()
                    reason = prefilter(content, get("max_stars_repo_path"), ext, get("avg_line_length"),
                                       get("max_line_length"), get("alphanum_fraction"))
                    repo = get("max_stars_repo_name") or "unknown"
                    if not reason:
                        key = content_key(content)
                        if key in seen:
                            reason = "duplicate"
                        elif per_repo[repo] >= args.per_repo:
                            reason = "repo_cap"
                        else:
                            seen.add(key)
                            per_repo[repo] += 1
                    reasons[reason or "kept"] += 1
                    if reason:
                        continue
                    kept += 1
                    out.write(json.dumps({
                        "id": f"stack-{kept:06d}", "code": content, "ext": ext, "source": "the-stack-dedup",
                        "repo": repo, "path": get("max_stars_repo_path"), "stars": get("max_stars_count"),
                        "name": component_name(content), "group": repo}, ensure_ascii=False) + "\n")
            out.flush()
            os.remove(path)
            top = {k: v for k, v in reasons.most_common() if k != "not_rn"}
            print(f"[{i + 1}/{len(plan)}] {name}  kept={kept}  {time.time() - t0:.0f}s  {top}", flush=True)
            if kept >= args.target:
                print("Target reached.", flush=True)
                break
        for f in futures[i + 1:]:
            f.cancel()
    out.close()
    print(json.dumps({"kept": kept, "repos": len(per_repo), "reasons": dict(reasons)}), flush=True)


if __name__ == "__main__":
    main()
