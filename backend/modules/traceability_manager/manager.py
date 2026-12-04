"""Module 03: map approved requirements to generated artifacts and checks."""


# Traceability matrix: links each requirement to its own generated screen file, the shared shell and the
# components that screen imports, so every line of the export can be explained by a requirement.
def build_traceability(p, config, components, screen_configs, rag_comps):
    rag_by_page = {
        page: [c["id"] for c in components if page in c.get("screens", [])]
        for page in config["pages"]
    }
    screen_files = p.get("screen_files") or {}
    rows = []
    for i, r in enumerate(x for x in p["requirements"] if x["approved"]):
        page = r["page"]
        screen = screen_files.get(page)
        uses_card = page in ("home", "products", "search")
        uses_planned = page in ("home", "products") and screen_configs.get(page, {}).get("composition")
        rows.append({
            "requirement": r["id"],
            "page": page,
            "components": ["CMP-001"] if uses_card else [],
            "references": rag_by_page.get(page, []),
            "files": ([screen] if screen else [])
            + ["src/screens/index.js", "src/AppShell.jsx", "src/config.json", "App.jsx"]
            + (["src/components/PlannedCommerce.jsx"] if uses_planned else [])
            + (["src/components/ProductCard.jsx"] if uses_card else [])
            + (["src/rag_components.json"] if rag_comps else []),
            "test": f"TEST-{i + 1:03}",
        })
    return rows
