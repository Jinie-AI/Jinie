"""Build the code-model dataset locally: validate GitHub components, write a request for each, merge Jinie's own.

1. Every candidate is validated and normalised with esbuild (training/kaggle/code/rn_validate.mjs): TS stripped to
   JavaScript, JSX preserved, React in scope, default export, only react / react-native / @expo/vector-icons.
2. Each component gets a developer-style request derived from its own code (name, props, visible text, building
   blocks, behaviour). Deterministic and free: no language-model API is used.
3. Jinie's catalogue components (training/data/code.jsonl) are added with their original requests.
4. Splits are by repository, so test components come from projects the model never saw during training.

    python training/local/build_dataset.py --candidates D:/Jinie-models/data/candidates.jsonl --out D:/Jinie-models/data/code_dataset.jsonl
"""
import argparse
import json
import random
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "training/kaggle/code"))
from code_data import component_name, content_key, split_for  # noqa: E402

BLOCKS = {
    "FlatList": "a scrollable list", "SectionList": "a sectioned list", "ScrollView": "a scrolling layout",
    "TextInput": "a text input", "Image": "an image", "ImageBackground": "a background image",
    "Modal": "a modal", "Switch": "a toggle switch", "ActivityIndicator": "a loading spinner",
    "Pressable": "pressable areas", "TouchableOpacity": "touchable buttons", "Button": "a button",
    "SafeAreaView": "a safe-area container", "KeyboardAvoidingView": "keyboard-aware layout",
}
BEHAVIOUR = [
    (r"\buseState\b", "keeps its own state"),
    (r"\buseEffect\b", "runs an effect when it mounts or updates"),
    (r"\bAnimated\b", "animates smoothly"),
    (r"\bonPress\b", "responds to presses"),
    (r"\bonChangeText\b", "updates as the user types"),
    (r"\bfetch\(", "loads data from a URL"),
    (r"\bAlert\.alert\b", "shows an alert"),
    (r"\b(?:Ionicons|MaterialIcons|FontAwesome|Feather|AntDesign|MaterialCommunityIcons)\b", "uses vector icons"),
    (r"\bdisabled\b", "supports a disabled state"),
    (r"\bkeyExtractor\b", "renders items from data"),
]


def props_of(code, name):
    patterns = [rf"function\s+{name}\s*\(\s*\{{([^}}]*)\}}", rf"(?:const|let)\s+{name}\s*=\s*\(\s*\{{([^}}]*)\}}",
                r"export\s+default\s+function\s*\w*\s*\(\s*\{([^}]*)\}"]
    for pattern in patterns:
        m = re.search(pattern, code) if name else None
        if m:
            props = [re.split(r"[=:]", p)[0].strip() for p in m.group(1).split(",")]
            return [p for p in props if re.fullmatch(r"[A-Za-z_]\w*", p)][:8]
    return []


def visible_text(code):
    texts = [t.strip() for t in re.findall(r">\s*([A-Z][^<>{}\n]{2,40}?)\s*<", code)]
    return list(dict.fromkeys(t for t in texts if len(t.split()) <= 6))[:3]


def humanise(name):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).lower()


def describe(code, rng):
    name = component_name(code) or "Component"
    props = props_of(code, name)
    blocks = [phrase for tag, phrase in BLOCKS.items() if re.search(rf"<{tag}\b", code)][:4]
    behaviour = [phrase for pattern, phrase in BEHAVIOUR if re.search(pattern, code)][:4]
    texts = visible_text(code)
    kind = "screen" if re.search(r"Screen$|Page$|^App$", name) else "component"
    parts = []
    style = rng.random()
    if style < .3 and props:
        parts.append(f"Generate a React Native {name} with {', '.join(props)} props.")
    elif style < .65:
        parts.append(f"Create a React Native {humanise(name)} {kind} called {name}.")
    else:
        parts.append(f"Build a {humanise(name)} {kind} for a React Native app.")
    if blocks:
        parts.append("It uses " + ", ".join(blocks) + ".")
    if behaviour:
        parts.append("It " + ", ".join(behaviour) + ".")
    if texts and rng.random() < .8:
        parts.append("Show text such as " + ", ".join(f'"{t}"' for t in texts) + ".")
    if props and style >= .3:
        parts.append("Props: " + ", ".join(props) + ".")
    parts.append(f"Export default {name}.")
    return " ".join(parts)


def _declared(code, name):
    return re.search(rf"\b(?:const|let|var|function|class)\s+{name}\b", code)


def proper_name(code, path):
    """Tidy esbuild's bundling names (`var Button_default = Button`, `styles_default`, `card_default`) into normal
    code. Returns None when a leftover cannot be resolved cleanly."""
    # `var A_default = B;` is only an alias: use B everywhere and drop the line.
    for alias, target in re.findall(r"^var (\w+_default) = (\w+);\n", code, re.M):
        if not target.endswith("_default"):
            code = re.sub(rf"^var {alias} = {target};\n", "", code, flags=re.M)
            code = re.sub(rf"\b{alias}\b", target, code)
    # The exported component itself: name it after its file (index.js -> its folder).
    m = re.search(r"export\s+default\s+(\w+_default)\b", code)
    if m:
        stem = re.sub(r"\.(?:jsx?|tsx)$", "", path.rsplit("/", 1)[-1])
        if stem.lower() == "index":
            stem = path.rsplit("/", 2)[-2] if path.count("/") >= 1 else "Component"
        new = "".join(w[:1].upper() + w[1:] for w in re.split(r"[^A-Za-z0-9]+", stem) if w) or "Component"
        new = new if new[0].isalpha() else "Component" + new
        if not _declared(code, new):
            code = re.sub(rf"\b{m.group(1)}\b", new, code)
    # Other leftovers (`styles_default`) take their plain name when it is free.
    for leftover in sorted(set(re.findall(r"\b([A-Za-z]\w*?)_default\b", code))):
        if not _declared(code, leftover):
            code = re.sub(rf"\b{leftover}_default\b", leftover, code)
    return None if re.search(r"\w_default\b", code) else code


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--candidates", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--jinie", default=str(ROOT / "training/data/code.jsonl"))
    p.add_argument("--jinie-max", type=int, default=900)
    args = p.parse_args()
    out = Path(args.out)
    rng = random.Random(42)

    validated = out.with_name("validated.jsonl")
    node = subprocess.run(["node", str(ROOT / "training/kaggle/code/rn_validate.mjs"), str(Path(args.candidates).resolve()),
                           str(validated.resolve())], cwd=ROOT / "frontend", capture_output=True, text=True)
    if node.returncode:
        raise SystemExit(node.stderr)
    print("validation:", node.stdout.strip())
    checked = {r["id"]: r for r in map(json.loads, validated.read_text(encoding="utf-8").splitlines())}

    rows, seen = [], set()
    for candidate in map(json.loads, Path(args.candidates).read_text(encoding="utf-8").splitlines()):
        result = checked.get(candidate["id"])
        if not result or not result["ok"]:
            continue
        code = proper_name(result["code"].strip(), candidate["path"])
        if not code:
            continue
        key = content_key(code)
        if key in seen:
            continue
        seen.add(key)
        rows.append({"id": candidate["id"], "source": "github", "repo": candidate["repo"],
                     "licence": candidate.get("licence"), "path": candidate["path"],
                     "description": describe(code, rng), "code": code,
                     "split": split_for(candidate["group"], test_pct=7, val_pct=3)})

    jinie = [json.loads(line) for line in Path(args.jinie).read_text(encoding="utf-8").splitlines() if line.strip()]
    rng.shuffle(jinie)
    added = 0
    for row in jinie:
        key = content_key(row["code"])
        if key in seen or added >= args.jinie_max:
            continue
        seen.add(key)
        added += 1
        rows.append({"id": "jinie-" + row["id"], "source": "jinie", "repo": "jinie/" + row["group_id"],
                     "licence": "project", "path": row["group_id"] + ".jsx", "description": row["description"],
                     "code": row["code"], "split": row["split"]})
    rng.shuffle(rows)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    stats = {"rows": len(rows), "by_source": Counter(r["source"] for r in rows),
             "by_split": Counter(r["split"] for r in rows),
             "github_repos": len({r["repo"] for r in rows if r["source"] == "github"}),
             "test_repos": sorted({r["repo"] for r in rows if r["split"] == "test" and r["source"] == "github"})[:40]}
    out.with_name("code_dataset_stats.json").write_text(json.dumps(stats, indent=1, default=dict))
    print(json.dumps(stats, indent=1, default=dict))
    print("\nEXAMPLE:", next(r["description"] for r in rows if r["source"] == "github"))


if __name__ == "__main__":
    main()
