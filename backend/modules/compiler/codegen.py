"""App-specific source generation.

The reviewed renderer template (studio/templates/AppView.jsx) holds every supported screen. For each
project this module writes a real, app-specific React Native project from it:

* src/ui.jsx            shared primitives (themed Text, contrast helper, app context)
* src/AppShell.jsx      state, actions, header, navigation (no screen bodies)
* src/screens/*.jsx     one file per APPROVED screen, with that screen's configuration written into it
                        and only the branch this app uses (e.g. planned composition vs. classic layout)
* src/screens/index.js  the app's own screen registry (only its screens)

The screen code is the same reviewed code the preview runs, so what the user previews is what they export.
"""
import json
import re

from modules.engine.domain import ROOT

TEMPLATE = ROOT / "backend/studio/templates/AppView.jsx"
INDENT = " " * 14
RN_NAMES = ["View", "ScrollView", "Pressable", "TextInput", "Image", "Linking", "Modal", "Platform", "StyleSheet"]
UI_NAMES = ["contrast", "TAB_LABELS", "TAB_ICONS"]
# Derived per screen from its own configuration instead of the shell's.
SCREEN_LOCALS = {"sc", "page", "currentLayout", "showHero", "showSearch", "showBadges"}
TITLES = {"home": "Home", "products": "Products", "search": "Search", "detail": "ProductDetail", "cart": "Cart",
          "checkout": "Checkout", "contact": "Contact", "about": "About", "settings": "Settings", "profile": "Profile"}


def _template():
    return TEMPLATE.read_text(encoding="utf-8")


def _split(text):
    lines = text.splitlines()
    shell_start = next(i for i, l in enumerate(lines) if l.startswith("export default function AppView("))
    first = next(i for i, l in enumerate(lines) if l == INDENT + '{page.startsWith("custom_") && (')
    footer = next(i for i, l in enumerate(lines) if l.startswith(INDENT + "<Text style={[s.footer"))
    region_end = max(i for i in range(first, footer) if lines[i] == INDENT + ")}")
    blocks, i = [], first
    while i <= region_end:
        line = lines[i]
        if line.startswith(INDENT + "{") and not line.startswith(INDENT + "{/*"):
            end = next(j for j in range(i + 1, region_end + 1) if lines[j] == INDENT + ")}")
            blocks.append((line.strip(), lines[i:end + 1]))
            i = end + 1
        else:
            i += 1
    return lines, shell_start, first, region_end, blocks


def _scope_names(lines, shell_start, first):
    """Every const/function/state name declared in the AppView body before the screen region."""
    body = "\n".join(lines[shell_start:first])
    names = set(re.findall(r"^\s{2}(?:const|function)\s+([A-Za-z_]\w*)", body, re.M))
    # Multi-declarator statements such as `const bg = ..., fg = ..., muted = ...;`
    for match in re.finditer(r"^\s{2}const\s+(?!\[)", body, re.M):
        depth, start = 0, match.end()
        for k in range(start, len(body)):
            ch = body[k]
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            elif ch == ";" and depth == 0:
                break
            elif ch == "," and depth == 0:
                declared = re.match(r"\s*([A-Za-z_]\w*)\s*=(?![=>])", body[k + 1:])
                if declared:
                    names.add(declared.group(1))
    for group in re.findall(r"^\s{2}const\s*\[([^\]]+)\]", body, re.M):
        names |= {n.strip() for n in group.split(",") if n.strip()}
    names |= {"config"}
    return sorted(names - {"ctx"})


def _block_for(head, page, has_composition):
    """Which template blocks a page uses, and how to rewrite each block's guard for this app."""
    if page.startswith("custom_"):
        return head == '{page.startsWith("custom_") && ('
    if head == '{(page === "home" || page === "products") && sc.composition && (':
        return page in ("home", "products") and has_composition
    if head.startswith(f'{{page === "{page}" && !sc.composition'):
        return not has_composition
    return head.startswith(f'{{page === "{page}" &&')


def _strip_guard(first_line):
    line = re.sub(r'\(page === "home" \|\| page === "products"\) && ', "", first_line)
    line = re.sub(r'page === "[a-z]+" && ', "", line)
    line = line.replace('page.startsWith("custom_") && ', "").replace("!sc.composition && ", "")
    return line.replace("sc.composition && ", "")


def component_name(page, taken):
    base = TITLES.get(page) or "".join(w.capitalize() for w in page.removeprefix("custom_").split("_")) or "Custom"
    name = base + "Screen"
    if name in taken:
        name = "Custom" + name
    taken.add(name)
    return name


def _uses(source, name):
    return re.search(rf"(?<![\w.]){re.escape(name)}\b", source) is not None


def screen_source(page, name, block_lines, screen_config, scope, requirement=None, app_name=""):
    body = [_strip_guard(block_lines[0])] + block_lines[1:] if block_lines else []
    jsx = "\n".join(l[8:] if l.startswith(" " * 8) else l for l in body)
    used = [n for n in scope if n not in SCREEN_LOCALS and _uses(jsx, n)]
    rn = [n for n in RN_NAMES if _uses(jsx, n)]
    ui = ["Text", "useApp"] + [n for n in UI_NAMES if _uses(jsx, n)]
    imports = ['import React from "react";']
    if rn:
        imports.append(f'import {{ {", ".join(rn)} }} from "react-native";')
    imports.append(f'import {{ {", ".join(ui)} }} from "../ui";')
    for component in ("ProductCard", "PlannedCommerce"):
        if _uses(jsx, component):
            imports.append(f'import {component} from "../components/{component}";')
    title = screen_config.get("title") or page.removeprefix("custom_").replace("_", " ").title()
    doc = f"// {title} screen of {app_name}." + (f" Implements {requirement['id']}: {requirement.get('description') or requirement.get('page')}" if requirement else "")
    locals_ = []
    if "page" in jsx or "sc" in jsx:
        locals_.append(f'  const page = "{page}";')
    locals_.append("  const sc = SCREEN;")
    derived = {"currentLayout": '  const currentLayout = sc.layout || config.layout || "grid";',
               "showHero": "  const showHero = sc.show_hero !== false;",
               "showSearch": "  const showSearch = sc.show_search !== false;",
               "showBadges": "  const showBadges = sc.show_badges !== false;"}
    for key, statement in derived.items():
        if _uses(jsx, key):
            locals_.append(statement)
            if key == "currentLayout" and "config" not in used:
                used.append("config")
    return "\n".join([
        *imports, "",
        doc,
        "const SCREEN = " + json.dumps(screen_config, ensure_ascii=False, indent=2) + ";", "",
        f"export default function {name}() {{",
        f"  const {{ {', '.join(sorted(used))} }} = useApp();" if used else "",
        *locals_,
        "  return (",
        "    <>",
        jsx,
        "    </>",
        "  );",
        "}", "",
    ])


def shell_source(text=None):
    text = text or _template()
    lines, shell_start, first, region_end, _ = _split(text)
    scope = _scope_names(lines, shell_start, first)
    header = lines[:shell_start]
    body = lines[shell_start:first] + [INDENT + "{Screen ? <Screen /> : null}"] + lines[region_end + 1:]
    source = "\n".join(body)
    source = source.replace("export default function AppView({", "export default function AppShell({\n  screens = {},", 1)
    ret = source.index("  return (\n    <ConfigContext.Provider")
    context = ("  const Screen = screens[page];\n"
               "  // Everything a screen may use: state, actions and theme values.\n"
               "  const ctx = { " + ", ".join(scope) + " };\n")
    source = source[:ret] + context + source[ret:]
    source = source.replace("<ConfigContext.Provider value={config}>",
                            "<ConfigContext.Provider value={config}>\n      <AppContext.Provider value={ctx}>", 1)
    source = source.replace("    </ConfigContext.Provider>", "      </AppContext.Provider>\n    </ConfigContext.Provider>", 1)
    # Keep the react / react-native imports; drop component imports the shell no longer needs.
    import_block = "\n".join(header[:next(i for i, l in enumerate(header) if l.startswith("const TAB_LABELS"))])
    for component in ("ProductCard", "PlannedCommerce"):
        if not _uses(source, component):
            import_block = re.sub(rf'^import {component} from "[^"]+";\n?', "", import_block, flags=re.M)
    import_block = import_block.replace(", createContext, useContext", "").replace("  Text as NativeText,\n", "")
    ui_import = 'import { Text, contrast, TAB_LABELS, TAB_ICONS, ConfigContext, AppContext, noLoad, noSave } from "./ui";'
    return import_block.rstrip() + "\n" + ui_import + "\n\n" + source + "\n", scope


def ui_source(text=None):
    text = text or _template()
    lines, shell_start, _, _, _ = _split(text)
    start = next(i for i, l in enumerate(lines) if l.startswith("const TAB_LABELS"))
    body = "\n".join(lines[start:shell_start])
    for decl in ("const TAB_LABELS", "const TAB_ICONS", "const ConfigContext", "function Text", "const noLoad",
                 "const noSave", "function contrast"):
        body = body.replace(decl, "export " + decl, 1)
    return ("// Shared UI primitives for the generated app: themed text, colour contrast and the app context.\n"
            'import React, { createContext, useContext } from "react";\n'
            'import { Text as NativeText, Platform } from "react-native";\n\n'
            + body.rstrip() + "\n\n"
            "export const AppContext = createContext(null);\n"
            "export const useApp = () => useContext(AppContext);\n")


def generate(pages, screen_configs, requirements, app_name):
    """Return {relative_path: source} for the app-specific part of the project."""
    text = _template()
    lines, shell_start, first, _, blocks = _split(text)
    shell, scope = shell_source(text)
    files = {"src/ui.jsx": ui_source(text), "src/AppShell.jsx": shell}
    by_page = {r["page"]: r for r in requirements}
    taken, registry = set(), []
    for page in pages:
        sc = screen_configs.get(page) or {}
        chosen = [b for head, b in blocks if _block_for(head, page, bool(sc.get("composition")))]
        if not chosen:
            continue
        name = component_name(page, taken)
        # A page normally maps to one block; merge if a page legitimately uses more than one.
        merged = chosen[0] if len(chosen) == 1 else (
            [INDENT + "{("] + [INDENT + "  <>"] + [l for b in chosen for l in b] + [INDENT + "  </>"] + [INDENT + ")}"])
        files[f"src/screens/{name}.jsx"] = screen_source(page, name, merged, sc, scope, by_page.get(page), app_name)
        registry.append((page, name))
    files["src/screens/index.js"] = (
        f"// Screens generated for {app_name}. Only the screens approved in its requirements are included.\n"
        + "".join(f'import {name} from "./{name}";\n' for _, name in registry)
        + "\nexport default {\n" + "".join(f'  {json.dumps(page)}: {name},\n' for page, name in registry) + "};\n")
    files["App.jsx"] = (
        "import React from 'react';\n"
        "import config from './src/config.json';\n"
        "import AppShell from './src/AppShell';\n"
        "import screens from './src/screens';\n"
        "import {loadState, saveState} from './src/storage';\n\n"
        f"// {app_name}: " + ", ".join(page for page, _ in registry) + "\n"
        "export default function App() {\n"
        "  return <AppShell config={config} screens={screens} loadState={loadState} saveState={saveState} />;\n"
        "}\n")
    return files, dict(registry)
