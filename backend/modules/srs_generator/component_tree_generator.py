"""Build the SRS component hierarchy from the accepted screens and the generated source files."""


def generate_component_tree(requirements, screen_configs, screen_files=None):
    screen_files = screen_files or {}
    pages = list(dict.fromkeys(item["page"] for item in requirements))
    tree = ["App.jsx -> AppShell (state, header, navigation) -> screens registry (src/screens/index.js)"]
    for page in pages:
        config = screen_configs.get(page, {})
        component = (screen_files.get(page) or f"{page} screen").split("/")[-1].removesuffix(".jsx")
        composition = config.get("composition")
        if page in ("home", "products") and composition:
            blocks = [
                block["kind"]
                for block in composition.get("blocks", [])
                if not (block["kind"] == "hero" and config.get("show_hero") is False)
                and not (block["kind"] == "search" and config.get("show_search") is False)
            ]
            tree.append(f"AppShell -> {component} -> PlannedCommerce -> " + " / ".join(blocks))
            if "collection" in blocks:
                tree.append(f"{component} -> collection -> ProductCard -> Image / Name / Price / Actions")
        elif page.startswith("custom_"):
            labels = [field.get("label", "Field") for section in config.get("sections", []) for field in section.get("fields", [])]
            tree.append(f"AppShell -> {component} -> Information sections -> " + " / ".join(labels))
        elif page in ("products", "search", "home"):
            tree.append(f"AppShell -> {component} -> ProductCard list")
        else:
            tree.append(f"AppShell -> {component} -> screen content and controls")
    return tree
