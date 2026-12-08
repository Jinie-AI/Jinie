"""Validated read-only custom information screens; no invented records or diagnoses."""
import re
from pydantic import BaseModel, ConfigDict, Field
from modules.component_generator.screen_contract import requested_custom_pages


class InformationField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=80)
    # Values intentionally come from reviewed project data, not generated diagnoses.
    value: str = Field(default="", max_length=500)


class InformationSection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=100)
    fields: list[InformationField] = Field(min_length=1, max_length=20)


def medical_record_request(prompt):
    if not re.search(r"\bmedical record\b", prompt, re.I):
        return None
    if re.search(r"\b(?:no|without|omit|remove|exclude|don'?t add|do not add)\s+(?:a |the )?medical record", prompt, re.I):
        return None
    labels = []
    for pattern, label in ((r"patient name", "Patient name"), (r"patient id", "Patient ID"),
                           (r"patient condition", "Patient condition"), (r"skin colou?r", "Skin colour")):
        if re.search(pattern, prompt, re.I):
            labels.append(label)
    return {"page": "custom_medical_record", "title": "Medical Record", "subtitle": "Record information",
            "sections": [{"title": "Patient details", "fields": [{"label": label, "value": ""} for label in labels or ["Record details"]]}]}


_SCREEN_FIELDS = {
    "doctor": ["Doctor name", "Specialization", "Contact information", "Availability"],
    "warranty": ["Warranty number", "Coverage", "Expiry date", "Status"],
    "invoice": ["Invoice number", "Date", "Total", "Status"],
    "tracking": ["Tracking ID", "Current status", "Estimated delivery", "Latest update"],
    "appointment": ["Service", "Date", "Time", "Status"],
    "booking": ["Name", "Phone number", "Date", "Time", "Notes"],
    "reservation": ["Name", "Phone number", "Date", "Time", "Guests"],
    "feedback": ["Name", "Email", "Message"],
    "recipe": ["Recipe name", "Ingredients", "Instructions", "Preparation time"],
    "course": ["Course title", "Instructor", "Schedule", "Progress"],
    "event": ["Event name", "Date", "Location", "Description"],
    "report": ["Report title", "Date", "Summary", "Status"],
}


def _title(page):
    return page.removeprefix("custom_").replace("_", " ").title()


_LOGIN = re.compile(r"(?:^|_)(?:log_?in|sign_?in|sign_?up|register|registration|auth)(?:_|$)")


def is_login_page(page):
    return bool(_LOGIN.search(page.removeprefix("custom_")))


def _stem(word):
    word = word.casefold()
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


# Screens that hold information or a form, never a product list.
_INFO_WORDS = re.compile(
    r"\b(?:info|information|details?|records?|faq|faqs|policy|policies|terms|privacy|help|support|contact|about|"
    r"booking|bookings|appointments?|reservations?|feedback|enquiry|inquiry|reviews?|blog|news|tracking|track|"
    r"orders?|history|reports?|dashboard|account|profile|settings?|notifications?|messages?|chat|events?|"
    r"schedule|location|locations|map|stores?|team|careers?|gallery|recipes?|courses?|doctors?|warranty|invoices?)\b")
# Screens that show a slice of the whole catalogue rather than their own products.
_ALL_PRODUCTS = re.compile(r"\b(?:sale|sales|deals?|offers?|discounts?|new arrivals?|best ?sellers?|bestselling|"
                           r"featured|trending|top selling|popular|favou?rites?|wish ?list|specials?|collections?)\b")
_SHOP = re.compile(r"\b(?:shop|store|sell|sells|selling|sale|buy|purchase|order|cart|bag|basket|menu|products?|"
                   r"catalog(?:ue)?|boutique|bakery|cafe|coffee|restaurant|marketplace|ecommerce|e-commerce)\b", re.I)
_LIST_INTRO = re.compile(
    r"^\s*(?:(?:that|which|where|who|should|must|will|would|can|could|to|it|we|i|you|also|only|just|is|are|"
    r"page|pages|screen|screens|section|sections|tab|tabs|category)\b\s*)*"
    r"(?:(?:selling|sells|sell|sold|offering|offers|offer|showing|shows|show|listing|lists|list|having|has|have|with|"
    r"including|includes|include|containing|contains|contain|featuring|features|feature|like|such as|stocking|stocks|"
    r"stock|adds|add|carrying|carries|carry|displaying|displays|display)\b\s*:?|:)\s*(?P<list>.+)$", re.I | re.S)


def _mentions(prompt, pages):
    """(start, end, page) for every place the brief names a custom screen, longest names first."""
    tokens = [(m.start(), m.end(), _stem(m.group())) for m in re.finditer(r"[a-z0-9]+", prompt.casefold())]
    found = []
    for page in pages:
        words = [_stem(w) for w in page.removeprefix("custom_").split("_") if w]
        for i in range(len(tokens) - len(words) + 1):
            if words and [t[2] for t in tokens[i:i + len(words)]] == words:
                start, end = tokens[i][0], tokens[i + len(words) - 1][1]
                # Count only references to the screen ("cakes page", "the cakes", "Cakes:"), not the same word
                # inside a product name ("chocolate cake", "sugar cookies").
                after = re.match(r"\s*(?:pages?|screens?|sections?|tabs?|category|categories|:)", prompt[end:], re.I)
                before = re.search(r"(?:^|[.;,:!?\n]|\b(?:the|a|an|for|on|in|to|of|my|our))\s*$", prompt[:start], re.I)
                if after or before:
                    found.append((start, end, page))
    # Drop a mention inside a longer one ("shoes" inside "formal shoes").
    found = [m for m in found if not any(o != m and o[0] <= m[0] and m[1] <= o[1] for o in found)]
    return sorted(found)


def _split_items(text):
    text = re.sub(r"(?:,?\s*\b(?:and|plus|also|then|or|as well as)\b\s*(?:a|an|the)?\s*)+$", "", text.strip(), flags=re.I)
    parts = re.split(r",|/|\band\b|\bor\b|\bplus\b|\bas well as\b", text, flags=re.I)
    items = []
    for part in parts:
        part = re.sub(r"\s+(?:\w+\s+)?(?:options?|only|items?|varieties|flavou?rs)\b.*$", "", part.strip(" .!:\"'“”"), flags=re.I)
        part = re.sub(r"^(?:a|an|the|some|our|different|various|many)\s+", "", part, flags=re.I).strip()
        if part:
            items.append(part)
    return items


def collection_items(prompt, page, pages=None):
    """Products the brief names for one custom screen, taken from the text right after each mention of that screen
    (up to the next screen it mentions or the end of the sentence):
    'a kids toys page that sells teddy bears, lego sets and puzzles', 'Cat toys: "feather wand", "laser pointer"',
    'the crochet flower section should have "rose", "sunflower", "lily"'. Empty when none are named."""
    pages = [p for p in (pages or [page]) if p.startswith("custom_")]
    if page not in pages:
        pages.append(page)
    mentions = _mentions(prompt, pages)
    items = []
    for index, (start, end, owner) in enumerate(mentions):
        if owner != page:
            continue
        stop = mentions[index + 1][0] if index + 1 < len(mentions) else len(prompt)
        sentence_end = re.search(r"[.!?;\n](?:\s|$)", prompt[end:])
        if sentence_end:
            stop = min(stop, end + sentence_end.start())
        scope = prompt[end:stop]
        # "with fields: name, id ..." describes an information record, never products.
        if re.search(r"\bfields?\b", scope, re.I):
            continue
        quoted = [m.group(1) for m in re.finditer(r"[\"“”]([^\"“”]{2,40})[\"“”]", scope)
                  if not re.search(r"\b(?:called|named|titled|name is|name it)\s*$", scope[:m.start()], re.I)]
        if quoted:
            items += quoted
            continue
        match = _LIST_INTRO.match(scope)
        listed = _split_items(match.group("list")) if match else []
        # Unquoted text counts only as a real list of short names (two or more).
        if len(listed) >= 2 and all(len(item.split()) <= 5 and not re.search(r"\b(?:page|screen|app)\b", item, re.I)
                                    for item in listed):
            items += listed
    cleaned = []
    for item in items:
        item = item.strip(" .!\"'“”")
        if 1 < len(item) <= 40 and item.casefold() not in {c.casefold() for c in cleaned}:
            cleaned.append(item[:1].upper() + item[1:])
    return cleaned[:12]


def collection_kind(prompt, page, pages=None):
    """'items' (own named products), 'generated' (a shop category with no items named), 'all' (a slice of the whole
    catalogue such as Sale or Best sellers), or None for information, form and login screens."""
    if is_login_page(page):
        return None
    title = _title(page).casefold()
    if _INFO_WORDS.search(title):
        return None
    if collection_items(prompt, page, pages):
        return "items"
    if _ALL_PRODUCTS.search(title):
        return "all"
    return "generated" if _SHOP.search(prompt) else None


def covered_by(page, others):
    """True when another custom screen already is this one under a different name ("custom_flowers" for
    "custom_crochet_flowers", "custom_login" for "custom_sign_up")."""
    words = {_stem(w) for w in page.removeprefix("custom_").split("_") if w}
    for other in others:
        if other == page or not other.startswith("custom_"):
            continue
        if is_login_page(page) and is_login_page(other):
            return True
        theirs = {_stem(w) for w in other.removeprefix("custom_").split("_") if w}
        if words and theirs and (words <= theirs or theirs <= words):
            return True
    return False


def align_collection_categories(pages, configs, products):
    """Match each collection screen to the product category the AI used for it ("Crochet Flowers" screen,
    "flowers" products) and give those products the screen's category, so the screen is never empty."""
    def words(text):
        return {_stem(w) for w in re.findall(r"[a-z0-9]+", (text or "").casefold())}

    used = set()
    for page in pages:
        config = configs.get(page) or {}
        category = config.get("category")
        if config.get("interaction") != "collection" or not category:
            continue
        if any(p.get("category") == category for p in products):
            used.add(category)
            continue
        target = words(category) | words(config.get("title")) | words(page.removeprefix("custom_").replace("_", " "))
        candidates = {p.get("category") for p in products if p.get("category") and p.get("category") not in used}
        best = max(candidates, key=lambda c: len(words(c) & target), default=None)
        if best and words(best) & target:
            for product in products:
                if product.get("category") == best:
                    product["category"] = category
            used.add(category)


def has_named_collections(prompt, pages):
    return any(collection_kind(prompt, p, pages) == "items" for p in pages if p.startswith("custom_"))


def collection_products(prompt, pages, products, business):
    """Add each collection screen's products to the catalogue (its category is the screen title): the items the brief
    names for it, or typical items for that kind of category when it names none."""
    from hashlib import sha256

    from modules.engine.catalog_builder import _price, build_products
    seed = sha256(prompt.encode()).hexdigest()[:8]
    next_id = max([int(p["id"]) for p in products if str(p.get("id", "")).isdigit()] + [0]) + 1
    for page in pages:
        if not page.startswith("custom_"):
            continue
        kind = collection_kind(prompt, page, pages)
        if kind not in ("items", "generated"):
            continue
        category = _title(page)
        if kind == "items":
            rows = [{"name": name, "icon": "✦", "price": _price(business, None, index, seed + name)}
                    for index, name in enumerate(collection_items(prompt, page, pages))]
        else:
            rows = build_products(f"We sell {category.casefold()}.", business, target=4)
        for index, row in enumerate(rows):
            name = row["name"]
            if any(p["name"].casefold() == name.casefold() and p.get("category") == category for p in products):
                continue
            products.append({
                "id": str(next_id), "name": name, "price": row["price"], "icon": row.get("icon") or "✦",
                "image_url": "", "badge": "New" if index == 0 else "", "rating": 4.8,
                "category": category, "description": f"{name}, part of our {category.casefold()} collection.",
                "search_term": name, "head_noun": name.split()[-1].casefold(),
            })
            next_id += 1
    return products


def _explicit_fields(prompt):
    match = re.search(
        r"\b(?:include|contain|show|display|fields?\s*(?:are|include)?)\s*:?[ ]+(.+?)(?:[.;]|$)",
        prompt,
        re.I,
    )
    if not match:
        return []
    value = re.split(r"\b(?:screen|page)\b", match.group(1), maxsplit=1)[0]
    # "..., and a booking page" starts the next screen, not another field.
    value = re.split(r",?\s+\band\s+(?:a|an|the)\s+\w+\s*$", value, maxsplit=1, flags=re.I)[0]
    fields = [re.sub(r"^(?:and|the|a|an)\s+", "", item.strip(), flags=re.I)
              for item in re.split(r",|\band\b", value, flags=re.I)]
    return [field[:80].strip().capitalize() for field in fields if 1 < len(field.strip()) <= 80][:12]


def generic_screen_request(prompt, page, use_explicit_fields=False):
    title = _title(page)
    lowered = title.casefold()
    fields = _explicit_fields(prompt) if use_explicit_fields else []
    if not fields:
        for keyword, suggestions in _SCREEN_FIELDS.items():
            if keyword in lowered:
                fields = suggestions
                break
    if not fields:
        fields = ["Title", "Description", "Status", "Notes"]
    return {
        "page": page,
        "title": title,
        "subtitle": f"View {title.casefold()} details",
        "layout": "grid" if any(word in lowered for word in ("report", "dashboard", "summary")) else "cards",
        "show_hero": False,
        "show_search": False,
        "show_badges": False,
        "reference_components": [],
        "sections": [{
            "title": "Details",
            "fields": [{"label": label, "value": ""} for label in fields],
        }],
    }


# Custom screens: preserve requested fields and empty initial values; explicit form requests enable local entry and saving.
def complete_custom_screens(prompt, pages, configs, requirements):
    explicit = medical_record_request(prompt)
    if explicit:
        page = next((p for p in pages if p.startswith("custom_") and
                     ("medical" in p or "medical record" in configs.get(p, {}).get("title", "").casefold())), explicit["page"])
        explicit["page"] = page
        if page not in pages:
            pages.append(page)
        # Preserve generated grouping, but ensure every explicitly requested field exists.
        config = configs.setdefault(page, explicit)
        config["title"] = config.get("title") or explicit["title"]
        config["sections"] = config.get("sections") or explicit["sections"]
        found = {f["label"].casefold() for s in config["sections"] for f in s["fields"]}
        missing = [f for f in explicit["sections"][0]["fields"] if f["label"].casefold() not in found]
        if missing:
            config["sections"].append({"title": "Requested details", "fields": missing})
    discovered = [page for page in requested_custom_pages(prompt) if page in pages or not covered_by(page, pages)]
    custom_pages = list(dict.fromkeys([page for page in pages if page.startswith("custom_")] + discovered))
    for page in discovered:
        if page not in pages:
            pages.append(page)
    for page in custom_pages:
        if page not in configs or not configs[page].get("sections"):
            # Scope fields to their own screen rather than using the first field list
            # in a multi-screen prompt for every page.
            name = page.removeprefix("custom_").replace("_", " ")
            match = re.search(re.escape(name) + r"\s+(?:screen|page)\b([^.;]*)", prompt, re.I)
            context = match.group(1) if match else prompt
            configs[page] = generic_screen_request(context, page, bool(match) or len(custom_pages) == 1)
    for page in pages:
        if not page.startswith("custom_"):
            continue
        config = configs.setdefault(page, {"page": page, "title": _title(page)})
        title = config.get("title") or _title(page)
        # The AI planner's choice of screen type wins; the rules decide only screens it did not plan.
        ai_choice = config.get("interaction")
        if ai_choice == "collection":
            config["category"] = config.get("category") or _title(page)
            if not config.get("sections"):
                config["sections"] = [{"title": "Collection", "fields": [{"label": title, "value": ""}]}]
            requirements.setdefault(page, f"Display the {title} screen listing the {config['category'].casefold()} "
                                          "products. Each product opens its details and can be added to the bag.")
            continue
        if is_login_page(page) and ai_choice in (None, "login"):
            # A login/sign-up screen is a local form (email + password), not an information page.
            config.update(title=title, subtitle=config.get("subtitle") or "Sign in to your account",
                          interaction="login", sections=[{"title": "Sign in", "fields": [
                              {"label": "Email", "value": ""}, {"label": "Password", "value": ""}]}])
            requirements[page] = (f"Display the {title} screen with Email and Password fields. Validate a well-formed "
                                  "email and a password of at least 6 characters, then confirm sign-in on this device. "
                                  "No remote authentication occurs.")
            continue
        kind = collection_kind(prompt, page, pages) if ai_choice is None else None
        if kind:
            # A shop category screen is a product collection, not an information page.
            items = collection_items(prompt, page, pages)
            category = "" if kind == "all" else _title(page)
            config.update(title=title, subtitle=config.get("subtitle") or f"Our {title.casefold()} collection",
                          interaction="collection", category=category,
                          sections=[{"title": "Collection", "fields": [{"label": i, "value": ""} for i in items or [title]]}])
            listing = ("only these products: " + ", ".join(items)) if items else (
                f"the {title.casefold()} products" if category else "products from the whole catalogue")
            requirements[page] = (f"Display the {title} screen listing {listing}. Each product opens its details and "
                                  "can be added to the bag when the cart exists.")
            continue
        sections = [InformationSection.model_validate(s).model_dump() for s in config.get("sections", [])]
        if not sections:
            raise ValueError("A requested custom screen has no information fields. Please clarify its content.")
        for section in sections:
            for field in section["fields"]:
                field["value"] = ""  # Do not fabricate personal or clinical records.
        config["sections"] = sections
        # Infer behavior from this screen's own sentence, not unrelated screens.
        title_words = page.removeprefix("custom_").replace("_", " ")
        context = next((sentence for sentence in re.split(r"[.;\n]", prompt)
                        if title_words in sentence.casefold()), "")
        readonly = bool(re.search(r"\bread[- ]only\b|\bview only\b|\bdo not (?:edit|save)\b", context, re.I))
        editable = bool(re.search(r"\b(?:form|editable|editing|enter|input|submit|save)\b", context, re.I)) or \
            bool(re.search(r"\b(?:booking|bookings|book|appointments?|reservations?|feedback|enquiry|inquiry)\b",
                           title_words))
        config["interaction"] = "form" if (editable or ai_choice == "form") and not readonly else "information"
        labels = [f["label"] for s in sections for f in s["fields"]]
        behavior = (" Allow the user to enter these fields, validate non-empty values and save the record on this device. No remote submission occurs."
                    if config["interaction"] == "form" else " Show Not provided for missing values. This screen is read-only.")
        requirements[page] = f"Display the {config.get('title') or page} screen with labelled fields: " + ", ".join(labels) + "." + behavior
    # A shop built from custom category screens still needs its home, product details and bag.
    if any(configs.get(p, {}).get("interaction") == "collection" for p in pages):
        from modules.component_generator.screen_contract import CAPABILITIES, excluded_pages
        excluded = excluded_pages(prompt)
        browsing_only = re.search(r"\b(?:read.only|catalog(?:ue)? only|brows(?:e|ing) only|no purchasing)\b", prompt, re.I)
        for page in ("home", "detail", "cart"):
            if page in pages or page in excluded or (page == "cart" and browsing_only) or len(pages) >= 10:
                continue
            pages.insert(0, page) if page == "home" else pages.append(page)
            requirements.setdefault(page, CAPABILITIES[page])
    if len(pages) > 10:
        raise ValueError("This request exceeds the current limit of ten screens. Reduce the requested screens.")
