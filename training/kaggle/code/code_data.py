"""Code dataset logic: React Native file filters, description prompts, cleaning and splits.

Pure Python; embedded into the Kaggle notebooks and unit-tested locally.
"""
import hashlib
import random
import re

# Generated components may only import these (all ship with an Expo app).
ALLOWED_IMPORTS = ("react", "react-native", "@expo/vector-icons")
ALLOWED_IMPORT_PREFIXES = ("@expo/vector-icons/",)

# One prompt used for training AND backend inference (saved as jinie_prompt.json).
SYSTEM_PROMPT = (
    "You are Jinie's React Native component generator. Write ONE self-contained React Native "
    "function component in JavaScript (JSX). Import only from 'react', 'react-native' and "
    "'@expo/vector-icons'. Use StyleSheet or inline styles, sensible default props, and accessibility "
    "labels on touchable elements. Export the component as the default export. Output only the code."
)

_IMPORT_RE = re.compile(r"""(?:import\s[^'"]*?from\s*|import\s*|require\(\s*)['"]([^'"]+)['"]""")
_JSX_RE = re.compile(r"<(View|Text|Pressable|TouchableOpacity|TouchableHighlight|Image|ScrollView|FlatList|SafeAreaView|TextInput|ImageBackground)\b")
_CLASS_RE = re.compile(r"\bextends\s+(?:React\.)?(?:Pure)?Component\b")
_BAD_PATH_RE = re.compile(r"(?:^|/)(?:__tests__|__mocks__|tests?|spec|stories|storybook|node_modules|dist|build|vendor)(?:/|$)|\.(?:test|spec|stories)\.", re.I)
_RN_IMPORT_RE = re.compile(r"""from\s*['"]react-native['"]""")


def import_sources(code):
    return _IMPORT_RE.findall(code)


def imports_allowed(code):
    for src in import_sources(code):
        if src in ALLOWED_IMPORTS or src.startswith(ALLOWED_IMPORT_PREFIXES):
            continue
        return False
    return True


def prefilter(content, path, ext, avg_line_length=None, max_line_length=None, alphanum_fraction=None):
    """Cheap filter on raw Stack files before Node validation. Returns reason or None."""
    if ext not in ("js", "jsx", "tsx"):
        return "ext"
    if not _RN_IMPORT_RE.search(content):
        return "not_rn"
    if "export default" not in content:
        return "no_default_export"
    if _BAD_PATH_RE.search(path or ""):
        return "path"
    if _CLASS_RE.search(content):
        return "class_component"
    if not _JSX_RE.search(content):
        return "no_jsx"
    lines = content.count("\n") + 1
    if lines < 20 or lines > 300 or len(content) > 9000:
        return "size"
    if (max_line_length or 0) > 200 or (avg_line_length or 0) > 90:
        return "long_lines"
    if alphanum_fraction is not None and alphanum_fraction < .3:
        return "low_alnum"
    head = content[:600]
    if "@flow" in head or "@generated" in head or "auto-generated" in head.lower():
        return "flow_or_generated"
    if not imports_allowed(content):
        return "imports"
    return None


def content_key(code):
    return hashlib.sha1(re.sub(r"\s+", "", code).encode()).hexdigest()


def component_name(code):
    m = re.search(r"export\s+default\s+(?:function\s+)?([A-Z][A-Za-z0-9_]*)", code)
    if m:
        return m.group(1)
    m = re.search(r"(?:const|function)\s+([A-Z][A-Za-z0-9_]*)\s*(?:=|\()", code)
    return m.group(1) if m else None


DESCRIBE_SYSTEM = ("You write the request a developer would type into an AI tool to get a given React "
                   "Native component built. Output only the request text.")
DESCRIBE_STYLES = [
    ("one short sentence", .25),
    ("two or three sentences", .45),
    ("a short paragraph followed by a few bullet points listing props and behaviour", .30),
]


def describe_prompt(code, rng, name=None):
    style = rng.choices([s for s, _ in DESCRIBE_STYLES], [w for _, w in DESCRIBE_STYLES])[0]
    naming = (f"Ask for a component named {name}. " if name and rng.random() < .6
              else "Do not mention the component's name. ")
    return (
        "Here is a React Native component:\n```jsx\n" + code + "\n```\n\n"
        f"Write the request, as {style}, that would lead a developer to build exactly this component. "
        "Describe what it displays, its layout and look, what happens on presses or input, and the props "
        f"it accepts (by name). {naming}Do not include any code, file names, or import statements, and do "
        "not say 'this component' — write it as a request for something new."
    )


PREAMBLE = re.compile(r"^(?:(?:sure|certainly|of course|absolutely)\b[^\n:]*?(?:[:!.,]\s*|\s+(?=here)))?"
                      r"(?:here(?:'s| is)\b[^\n:]*:\s*)?", re.I)


def clean_description(text):
    text = text.strip().strip('"').strip()
    text = PREAMBLE.sub("", text).strip().strip('"').strip()
    words = len(text.split())
    if words < 6 or words > 220 or "```" in text or "import " in text or "export default" in text:
        return None
    return text


def split_for(group, test_pct=2, val_pct=2):
    bucket = int(hashlib.md5(group.encode()).hexdigest(), 16) % 100
    return "test" if bucket < test_pct else "validation" if bucket < test_pct + val_pct else "train"


def jinie_rows(seed_rows, rng):
    """Seed pairs from training/data/code.jsonl: unique code per component, new descriptions later."""
    seen, out = set(), []
    for row in seed_rows:
        key = content_key(row["code"])
        if key in seen:
            continue
        seen.add(key)
        out.append({"id": f"jinie-{len(out):05d}", "code": row["code"], "ext": "jsx", "source": "jinie",
                    "repo": "jinie/" + row["component"], "path": row["component"] + ".jsx",
                    "name": row["component"], "group": f"jinie-{key[:8]}"})
    rng.shuffle(out)
    return out
