"""Shared SRS content for the website, PDF and Markdown exports.

Structure follows IEEE 830 / ISO/IEC/IEEE 29148: introduction, overall description, specific requirements
(interfaces, functional requirements with acceptance criteria, use cases, non-functional and data
requirements), system models, traceability with live test results, and revision history.
User edits (purpose, users, constraints, assumptions, priorities, acceptance criteria, NFRs) are stored on
the project and always take precedence over generated defaults.
"""
from .component_tree_generator import generate_component_tree
from .entity_generator import generate_entities
from .non_functional_requirement_generator import non_functional_requirement_entries
from .sitemap_generator import generate_sitemap
from .technology_stack_identifier import technology_stack_entries

ACCEPTANCE = {
    "home": ["Given the app is opened, when the Home screen loads, then the brand name, featured items and navigation to the other approved screens are visible."],
    "products": ["Given the catalogue is shown, when the user taps \"Add to bag\" on a product, then the bag count increases by one and a confirmation appears.",
                 "When the user taps a product, then its detail is shown."],
    "detail": ["Given a product was selected, then its name, price, description and an add-to-bag action are shown."],
    "search": ["When the user types text that matches no product, then \"No products match your search.\" is shown.",
               "When the user types a product name or category, then only matching products are listed."],
    "cart": ["Given the bag is empty, then an empty-bag message is shown.",
             "Given items are in the bag, when a quantity is changed, then the line and total amounts update."],
    "checkout": ["When the user places an order without a name or with an address shorter than 8 characters, then the order is refused with a message.",
                 "When the name and address are valid, then a cash-on-delivery demo order is saved on the device and the bag is emptied."],
    "contact": ["Then the business email, phone or opening hours are shown, and tapping a link opens the matching phone app."],
    "about": ["Then the business story and values are shown."],
    "settings": ["When notifications are toggled, then the preference is kept after the app restarts.",
                 "When the user clears demo data, then the bag, orders and saved details are removed."],
    "profile": ["Then the customer's saved address and local order history are shown."],
}
PAGE_TITLES = {"home": "Home", "products": "Product catalogue", "detail": "Product detail", "search": "Search",
               "cart": "Shopping bag", "checkout": "Checkout", "contact": "Contact", "about": "About",
               "settings": "Settings", "profile": "Profile"}
DEFINITIONS = [
    ["SRS", "Software Requirements Specification (this document)"],
    ["FR / NFR", "Functional / Non-functional requirement"],
    ["REQ-nnn", "Stable identifier of an approved screen requirement, used for traceability"],
    ["Expo / EAS", "React Native toolchain and Expo Application Services (cloud builds and store submission)"],
    ["Expo Go", "Mobile app used to run the project during development by scanning a QR code"],
    ["APK / AAB", "Android installable package / Android App Bundle uploaded to Google Play"],
    ["COD", "Cash on delivery; the generated checkout records demo orders only"],
]


def page_title(page, configs):
    return (configs.get(page) or {}).get("title") or PAGE_TITLES.get(page) or page.removeprefix("custom_").replace("_", " ").title()


def acceptance_for(requirement, configs):
    if requirement.get("acceptance"):
        return requirement["acceptance"]
    page = requirement["page"]
    config = configs.get(page) or {}
    if page.startswith("custom_"):
        fields = [f.get("label") for s in config.get("sections", []) for f in s.get("fields", []) if f.get("label")]
        shown = f"the fields {', '.join(fields)} are shown" if fields else "its sections are shown"
        if config.get("interaction") == "form":
            return [f"When the {page_title(page, configs)} screen opens, then {shown} as editable inputs.",
                    "When the user saves with an empty field, then saving is refused with \"Complete each field before saving.\"",
                    "When every field is filled and saved, then the record is stored on the device."]
        return [f"When the {page_title(page, configs)} screen opens, then {shown}."]
    return ACCEPTANCE.get(page, [f"When the {page_title(page, configs)} screen opens, then its content and controls are shown."])


def use_cases(pages, configs, name):
    cases = []
    if {"products", "cart", "checkout"} <= set(pages):
        cases.append(["Browse and order", "Customer", "Open the catalogue → view a product → add to bag → review bag → enter name and address → place order",
                      "A demo COD order is saved and the bag is emptied", ", ".join(p for p in ("products", "detail", "cart", "checkout") if p in pages)])
    elif "products" in pages:
        cases.append(["Browse the catalogue", "Customer", "Open the catalogue → filter by category → open a product",
                      "Product details are visible", "products"])
    if "search" in pages:
        cases.append(["Find a product", "Customer", "Open Search → type a name or category → open a result",
                      "Matching products, or an empty-state message", "search"])
    if "contact" in pages:
        cases.append(["Contact the business", "Customer", f"Open Contact → choose email, call or WhatsApp",
                      f"The phone opens the chosen channel to reach {name}", "contact"])
    if {"profile", "settings"} & set(pages):
        cases.append(["Manage account data", "Customer", "Open Profile/Settings → review orders, address and preferences",
                      "Preferences are kept on the device", ", ".join(p for p in ("profile", "settings") if p in pages)])
    for page in pages:
        if page.startswith("custom_"):
            config = configs.get(page) or {}
            action = {"form": "fill in and save the record", "collection": "browse the products and add one to the bag",
                      "login": "sign in with an email and password"}.get(config.get("interaction"), "review the information")
            cases.append([page_title(page, configs), "Customer / staff", f"Open {page_title(page, configs)} → {action}",
                          "Record saved on the device" if config.get("interaction") == "form" else "Information shown", page])
    return [[f"UC-{i:02}"] + row for i, row in enumerate(cases, 1)]


def build_srs(p):
    requirements = p.get("requirements", [])
    configs = p.get("screen_configs") or p.get("spec", {}).get("screen_configs", {}) or {}
    spec = p.get("spec", {})
    meta = p.get("srs_meta") or {}
    name = p.get("name", "Untitled app")
    business = spec.get("business_label") or spec.get("business", "commerce")
    pages = [r["page"] for r in requirements]
    tests = p.get("tests") or []
    screen_files = p.get("screen_files") or {}
    sections = []

    def add(title, note="", entries=None, table=None):
        sections.append({"title": title, "note": note, "entries": entries or [], **({"table": table} if table else {})})

    purpose = meta.get("purpose") or (
        f"This document specifies the requirements of {name}, a {business} mobile application generated by Jinie "
        "from the customer's brief. It is the reference for building, reviewing, testing and accepting the app.")
    add("1. Introduction", "", [
        "1.1 Purpose: " + purpose,
        f"1.2 Scope: {name} provides {len(pages)} approved screens ({', '.join(page_title(x, configs) for x in pages)}). "
        "Cart, orders and form records are stored on the device. Payments, server accounts and fulfilment are out of scope.",
        "1.3 Original brief: " + (p.get("prompt") or "No brief supplied."),
        f"1.4 Document status: project revision {p.get('revision', 1)}, build revision {p.get('build_revision') or 'not built'}, "
        f"{sum(bool(r.get('approved')) for r in requirements)} of {len(requirements)} requirements accepted.",
    ], {"headers": ["Term", "Definition"], "rows": DEFINITIONS})

    users = meta.get("users") or [
        f"Customers of {name}: browse, search and order from a phone; no technical knowledge assumed.",
        f"{name} owner/staff: maintain the catalogue, contact details and content in src/config.json.",
    ]
    constraints = meta.get("constraints") or [
        "React Native with Expo SDK 58; runs in the current Expo Go app, as an Android APK/AAB build, on iOS and on the web.",
        "Application data (bag, orders, profile, records) is stored locally with AsyncStorage; no backend server is provisioned.",
        "Product images are referenced by URL and need a network connection.",
    ]
    assumptions = meta.get("assumptions") or [
        "The sample catalogue and contact details are replaced with real data before public release.",
        "Store publishing requires the owner's Google Play / Apple developer accounts.",
    ]
    add("2. Overall Description", "", [
        f"2.1 Product perspective: a standalone {business} storefront app. It is generated as an Expo project with one "
        "source file per approved screen and does not depend on Jinie at runtime.",
        "2.2 Product functions: " + "; ".join(f"{page_title(x, configs)}" for x in pages) + ".",
        *[f"2.3 User class: {u}" for u in users],
        f"2.4 Operating environment: Android 7+ and iOS 15+ phones and tablets, and modern browsers. Theme {p.get('design', {}).get('theme', 'light')}, "
        f"{p.get('design', {}).get('navigation', 'bottom')} navigation.",
        *[f"2.5 Constraint: {c}" for c in constraints],
        *[f"2.6 Assumption: {a}" for a in assumptions],
    ])

    add("3.1 External Interface Requirements", "", [
        f"User interface: {len(pages)} screens with {p.get('design', {}).get('navigation', 'bottom')} navigation, "
        f"primary colour {p.get('design', {}).get('primary', '')}, {p.get('design', {}).get('font', 'sans')} headings; every control has an accessible label.",
        "Software interfaces: AsyncStorage (device persistence), Linking (email/phone/WhatsApp hand-off), Expo runtime.",
        "Hardware interfaces: touch screen; no camera, location or payment hardware is used.",
        "Communication interfaces: HTTPS image loading only; no API calls are made by the generated app.",
    ])

    fr_rows = []
    for r in requirements:
        fr_rows.append([r.get("id", ""), page_title(r["page"], configs), r.get("priority", "Must"),
                        r.get("text", ""), "\n".join("• " + a for a in acceptance_for(r, configs)),
                        "Accepted" if r.get("approved") else "Pending review"])
    add("3.2 Functional Requirements", "Each requirement is one screen. Acceptance criteria are executed as behaviour tests on every build.",
        table={"headers": ["ID", "Screen", "Priority", "Requirement", "Acceptance criteria", "Status"], "rows": fr_rows})

    cases = use_cases(pages, configs, name)
    if cases:
        add("3.3 Use Cases", "", table={"headers": ["ID", "Use case", "Actor", "Main flow", "Outcome", "Screens"], "rows": cases})

    nfr = p.get("nfr", [])
    add("3.4 Non-Functional Requirements", "Quality targets are verified on the intended devices before release.",
        table={"headers": ["ID", "Category", "Requirement"], "rows": [[n.get("id", ""), n.get("category", "Quality"), n.get("text", "")] for n in nfr]}
        if nfr else None, entries=[] if nfr else non_functional_requirement_entries(nfr))
    add("3.5 Data Requirements", "Conceptual data model of the generated app; no server database schema is implied.",
        generate_entities(requirements, configs))

    add("4. System Models", "Component hierarchy and navigation derived from the approved screens.",
        ["Component tree:"] + ["  " + line for line in generate_component_tree(requirements, configs, screen_files)]
        + ["Navigation:"] + ["  " + line for line in generate_sitemap(requirements)])

    by_req = {}
    for t in tests:
        if t.get("requirement"):
            by_req.setdefault(t["requirement"], []).append(t)
    trace_rows = []
    for t in p.get("traceability", []):
        mine = [x for x in by_req.get(t["requirement"], []) if x.get("kind") == "behaviour"]
        acceptance = next((x for x in by_req.get(t["requirement"], []) if x.get("kind") == "acceptance"), None)
        trace_rows.append([t["requirement"], page_title(t["page"], configs), screen_files.get(t["page"], t["files"][0] if t.get("files") else ""),
                           t.get("test", ""), f"{sum(x['status'] == 'passed' for x in mine)}/{len(mine)}" if mine else "-",
                           (acceptance or {}).get("status", "not built").replace("_", " ")])
    add("5. Traceability Matrix", "Requirement → generated source → test, with the result of the latest build.",
        table={"headers": ["Requirement", "Screen", "Source file", "Test", "Behaviour checks", "Result"], "rows": trace_rows}
        if trace_rows else None, entries=[] if trace_rows else ["Build the app to generate the traceability matrix and test results."])
    passed = sum(t["status"] == "passed" for t in tests)
    failed = sum(t["status"] == "failed" for t in tests)
    add("6. Verification Summary", "", [
        f"Latest build: {passed} checks passed, {failed} failed, {sum(t['status'] == 'not_run' for t in tests)} manual/not run."
        if tests else "No build has been tested yet.",
        "Methods: behaviour tests in a headless browser, native compilation for Android and iOS, structural checks; "
        "device installation is a manual check.",
        "Release gaps: live payments, server-side authentication, order fulfilment and privacy policy need separate integration.",
    ])
    add("Appendix A. Technology Stack", "", technology_stack_entries(p))
    history = [[h.get("time", "")[:16].replace("T", " "), str(h.get("revision", "")), h.get("change", "")]
               for h in p.get("srs_history", [])]
    history += [[e.get("time", "")[:16].replace("T", " "), "", f"Source edit: {e.get('file')}"
                 + (f" (affects {', '.join(e.get('affected_requirements', []))})" if e.get("affected_requirements") else "")]
                for e in p.get("edits", [])]
    add("Appendix B. Revision History", "", table={"headers": ["Time (UTC)", "Revision", "Change"], "rows": sorted(history)}
        if history else None, entries=[] if history else ["Initial generated specification."])
    editable = {"purpose": purpose, "users": users, "constraints": constraints, "assumptions": assumptions,
                "acceptance": {r["id"]: acceptance_for(r, configs) for r in requirements},
                "priority": {r["id"]: r.get("priority", "Must") for r in requirements}}
    return {"name": name, "revision": p.get("revision", 1), "sections": sections, "editable": editable}


def _md_cell(value):
    return str(value).replace("|", "/").replace("\n", "<br>")


def srs_markdown(p):
    doc = build_srs(p)
    parts = [f"# {doc['name']} - Software Requirements Specification", f"Revision {doc['revision']}"]
    for section in doc["sections"]:
        parts.append(f"## {section['title']}")
        if section["note"]:
            parts.append(f"_{section['note']}_")
        if section["entries"]:
            parts.append("\n".join("- " + entry.replace("\n", "\n  ") for entry in section["entries"]))
        table = section.get("table")
        if table:
            rows = ["| " + " | ".join(table["headers"]) + " |", "|" + "---|" * len(table["headers"])]
            rows += ["| " + " | ".join(_md_cell(c) for c in row) + " |" for row in table["rows"]]
            parts.append("\n".join(rows))
    return "\n\n".join(parts) + "\n"
