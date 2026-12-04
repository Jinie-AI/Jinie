"""Small deterministic checks; never label these as behavioural/device tests."""
import json
import shutil
import subprocess

from modules.engine.domain import ROOT
from modules.component_generator.composition import Composition
from modules.component_generator.screen_contract import CAPABILITIES
from modules.component_generator.custom_screens import InformationSection
import re

def native_bundle(source, platform):
    """Compile the exported native entry (index.js) like Metro does for Android/iOS."""
    node = shutil.which("node")
    if not node:
        return False, "Node.js not installed"
    result = subprocess.run([node, str(ROOT / "scripts/check-native-bundle.mjs"), str(source), platform],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    return result.returncode == 0, (result.stderr or result.stdout).strip()[-600:]


def check_artifacts(source, preview, config):
    results = []
    def record(identifier, name, passed):
        results.append({"id": identifier, "requirement": None, "name": name,
                        "status": "passed" if passed else "failed", "kind": "structural"})
    required = ["App.jsx", "index.js", "package.json", "app.json", "src/config.json",
                "src/AppShell.jsx", "src/ui.jsx", "src/screens/index.js", "src/components/ProductCard.jsx",
                "src/storage.js", "src/storage.web.js"]
    record("FILES-001", "Required project files exist and are non-empty",
           all((source / f).is_file() and (source / f).stat().st_size > 0 for f in required))
    registry = (source / "src/screens/index.js").read_text(encoding="utf-8") if (source / "src/screens/index.js").is_file() else ""
    registered = dict(re.findall(r'^\s+"([a-z0-9_]+)": (\w+),$', registry, re.M))
    screen_files = {p.stem for p in (source / "src/screens").glob("*.jsx")}
    record("SCREENS-001", "Every approved screen has its own generated file and registry entry",
           bool(config.get("pages")) and all(registered.get(page) in screen_files for page in config.get("pages", [])))
    record("SCREENS-002", "Export contains only the approved screens",
           set(registered) == set(config.get("pages", [])) and set(registered.values()) == screen_files)
    missing_imports = []
    for file in list((source / "src/screens").glob("*.jsx")) + [source / "src/AppShell.jsx"]:
        if not file.is_file():
            continue
        code = file.read_text(encoding="utf-8")
        imported = set(re.findall(r"import\s+(\w+)", code)) | {
            name.strip().split(" as ")[-1] for group in re.findall(r"import\s*(?:\w+\s*,\s*)?\{([^}]*)\}", code)
            for name in group.split(",") if name.strip()}
        local = set(re.findall(r"(?:function|const)\s+([A-Z]\w*)", code))
        for tag in set(re.findall(r"<([A-Z]\w*)", code)) - imported - local:
            missing_imports.append(f"{file.name}:{tag}")
    record("IMPORTS-001", "Every JSX component used by a screen is imported"
           + (f" (missing: {', '.join(sorted(missing_imports))})" if missing_imports else ""), not missing_imports)
    for platform in ("android", "ios"):
        ok, detail = native_bundle(source, platform)
        record(f"NATIVE-{platform.upper()}-001",
               f"Exported app entry compiles for {platform.title()} (index.js -> App -> screens)"
               + ("" if ok else f": {detail}"), ok)
        results[-1]["kind"] = "compilation"
    try:
        package = json.loads((source / "package.json").read_text(encoding="utf-8"))
        app = json.loads((source / "app.json").read_text(encoding="utf-8"))["expo"]
        identifiers_ok = bool(re.fullmatch(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+", app["android"]["package"])) and \
            app["ios"]["bundleIdentifier"] == app["android"]["package"]
        expo_ok = package["dependencies"]["expo"].lstrip("~^").startswith("58.")
    except (OSError, ValueError, KeyError):
        identifiers_ok = expo_ok = False
    record("EXPO-001", "Project targets the current Expo SDK (runs in the latest Expo Go)", expo_ok)
    record("STORE-001", "App has valid Android package and iOS bundle identifiers for store builds", identifiers_ok)
    record("PREVIEW-001", "Preview HTML and JavaScript artifacts exist",
           all((preview / f).is_file() and (preview / f).stat().st_size > 0 for f in ("index.html", "app.js")))
    pages = config.get("pages", [])
    record("ROUTES-001", "Screen IDs are supported, unique and include checkout dependencies",
           bool(pages) and all(p in CAPABILITIES or re.fullmatch(r"custom_[a-z][a-z0-9_]{0,39}", p) for p in pages)
           and len(pages) == len(set(pages))
           and ("checkout" not in pages or "cart" in pages))
    valid = True
    configs = config.get("screen_configs") or {}
    for page in pages:
        if page.startswith("custom_"):
            sections = configs.get(page, {}).get("sections", [])
            try:
                if not sections:
                    valid = False
                for section in sections:
                    InformationSection.model_validate(section)
            except (ValueError, TypeError):
                valid = False
        composition = configs.get(page, {}).get("composition")
        if composition:
            try:
                Composition.model_validate(composition)
            except (ValueError, TypeError):
                valid = False
            if page in ("home", "products") and not (source / "src/components/PlannedCommerce.jsx").is_file():
                valid = False
    record("LAYOUT-001", "Saved compositions validate and required renderer exists", valid)
    try:
        json.loads((source / "package.json").read_text(encoding="utf-8"))
        package_valid = True
    except (OSError, ValueError):
        package_valid = False
    record("PACKAGE-001", "Exported package manifest is valid JSON", package_valid)
    return results
