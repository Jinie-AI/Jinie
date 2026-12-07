"""Collect real React Native components from permissively licensed GitHub repositories (no account, no token).

* GitHub's public repository search finds React Native UI / example / template repositories (MIT, Apache-2.0,
  BSD, ISC, Unlicense, CC0 only).
* Each repository is shallow-cloned (large files skipped) and every .js/.jsx/.tsx file goes through the same
  filters as the Kaggle pipeline (code_data.prefilter): a function component with a default export that
  imports only react, react-native and @expo/vector-icons.
* The official React Native docs (facebook/react-native-website) add their runnable "SnackPlayer" examples.

    python training/local/collect_github.py --work D:/Jinie-models/repos --out D:/Jinie-models/data/candidates.jsonl
"""
import argparse
import json
import re
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kaggle/code"))
from code_data import component_name, content_key, prefilter  # noqa: E402

PERMISSIVE = {"mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause", "isc", "unlicense", "cc0-1.0", "0bsd"}
QUERIES = [
    "react native ui components", "react-native components", "react native ui kit", "react native template",
    "react native examples", "react native app", "expo app", "react native starter", "react native screens",
    "react native design", "react native animation examples", "react native tutorial", "expo examples",
    "react native ecommerce", "react native food app", "react native shop", "react native login screen",
    "react native dashboard", "react native clone", "react native card",
]
EXTRA = ["facebook/react-native-website", "expo/examples"]
SNACK = re.compile(r"```SnackPlayer[^\n]*\n(.*?)```", re.S)


def search(query, pages=2):
    found = []
    for page in range(1, pages + 1):
        for attempt in range(4):
            r = httpx.get("https://api.github.com/search/repositories",
                          params={"q": query + " in:name,description,topics", "sort": "stars", "order": "desc",
                                  "per_page": 100, "page": page},
                          headers={"Accept": "application/vnd.github+json", "User-Agent": "jinie-dataset-builder"},
                          timeout=30)
            if r.status_code == 403:  # unauthenticated search: 10 requests per minute
                time.sleep(20)
                continue
            r.raise_for_status()
            found += r.json().get("items", [])
            break
        time.sleep(7)
    return found


def clone(full_name, work):
    target = work / full_name.replace("/", "__")
    if target.exists():
        return target
    result = subprocess.run(["git", "clone", "--depth", "1", "--filter=blob:limit=200k", "--single-branch", "-q",
                             f"https://github.com/{full_name}.git", str(target)],
                            capture_output=True, text=True, timeout=600)
    return target if result.returncode == 0 else None


def files_of(repo_dir, full_name):
    if full_name == "facebook/react-native-website":
        for md in sorted((repo_dir / "docs").rglob("*.md")):
            for i, block in enumerate(SNACK.findall(md.read_text(encoding="utf-8", errors="ignore"))):
                ext = "tsx" if re.search(r":\s*(?:string|number|boolean)\b|interface\s", block) else "jsx"
                yield f"docs/{md.name}#{i}", block, ext
        return
    for path in repo_dir.rglob("*"):
        if path.suffix in (".js", ".jsx", ".tsx") and path.is_file() and ".git" not in path.parts:
            try:
                yield str(path.relative_to(repo_dir)).replace("\\", "/"), path.read_text(encoding="utf-8"), path.suffix[1:]
            except (UnicodeDecodeError, OSError):
                continue


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--work", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--max-repos", type=int, default=450)
    p.add_argument("--per-repo", type=int, default=40)
    args = p.parse_args()
    work, out = Path(args.work), Path(args.out)
    work.mkdir(parents=True, exist_ok=True)
    out.parent.mkdir(parents=True, exist_ok=True)

    repos = {}
    for query in QUERIES:
        for item in search(query):
            licence = ((item.get("license") or {}).get("spdx_id") or "").lower()
            if licence in PERMISSIVE and item["size"] < 300_000 and not item.get("fork"):
                repos.setdefault(item["full_name"], {"licence": licence, "stars": item["stargazers_count"]})
        print(f"{query!r}: {len(repos)} repositories so far", flush=True)
    for name in EXTRA:
        repos.setdefault(name, {"licence": "mit", "stars": 0})
    names = EXTRA + [n for n, _ in sorted(repos.items(), key=lambda kv: -kv[1]["stars"]) if n not in EXTRA]
    names = names[: args.max_repos]
    (out.parent / "repos.json").write_text(json.dumps({n: repos[n] for n in names}, indent=1))

    seen, reasons, kept = set(), Counter(), 0
    with open(out, "w", encoding="utf-8") as f, ThreadPoolExecutor(max_workers=8) as pool:
        for done, (name, repo_dir) in enumerate(zip(names, pool.map(lambda n: clone(n, work), names)), 1):
            if repo_dir is None:
                reasons["clone_failed"] += 1
                continue
            taken = 0
            for path, code, ext in files_of(repo_dir, name):
                if name == "facebook/react-native-website":
                    reason = None if "react-native" in code and "export default" in code else "snack"
                else:
                    reason = prefilter(code, path, ext)
                if reason:
                    reasons[reason] += 1
                    continue
                key = content_key(code)
                if key in seen:
                    reasons["duplicate"] += 1
                    continue
                if taken >= (400 if name == "facebook/react-native-website" else args.per_repo):
                    reasons["per_repo_cap"] += 1
                    continue
                seen.add(key)
                taken += 1
                kept += 1
                f.write(json.dumps({"id": f"gh-{kept:05d}", "code": code, "ext": ext, "source": "github",
                                    "repo": name, "licence": repos[name]["licence"], "path": path,
                                    "name": component_name(code), "group": name}, ensure_ascii=False) + "\n")
            if done % 25 == 0:
                print(f"{done}/{len(names)} repositories, {kept} components", flush=True)
    stats = {"repositories": len(names), "components": kept, "rejected": dict(reasons.most_common())}
    (out.parent / "collect_stats.json").write_text(json.dumps(stats, indent=1))
    print(json.dumps(stats, indent=1))


if __name__ == "__main__":
    main()
