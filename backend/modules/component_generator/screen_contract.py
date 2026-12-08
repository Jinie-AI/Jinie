"""Shared, executable scope for planning, review and generated screens."""

import re
from typing import Literal, Annotated
from pydantic import StringConstraints

PageId = Literal[
    "home",
    "products",
    "detail",
    "cart",
    "checkout",
    "contact",
    "about",
    "search",
    "settings",
    "profile",
] | Annotated[str, StringConstraints(pattern=r"^custom_[a-z][a-z0-9_]{0,39}$")]
BusinessId = Literal[
    "clothing",
    "food",
    "flowers",
    "electronics",
    "accessories",
    "furniture",
    "beauty",
    "books",
    "repair",
    "jewellery",
    "services",
]

CAPABILITIES = {
    "home": "Hero title/subtitle, product cards, optional search, category filters.",
    "products": "Product catalog with category filtering, names, prices and images.",
    "detail": "Product image, description, category, price and add-to-bag when cart exists.",
    "cart": "Increase/decrease quantities, remove items, subtotal; checkout if enabled.",
    "checkout": "Name and address validation, local cash-on-delivery demo order.",
    "search": "Search product names, categories and descriptions with an empty state.",
    "contact": "Contact information; placeholder details need owner review.",
    "about": "Brand story and description.",
    "settings": "Local demo preference toggle and clear local shopping data; no push delivery.",
    "profile": "Device-local customer details and order summary; no account authentication.",
}

PAGE_ALIASES = {
    "home": r"home(?:page|screen)?",
    "products": r"products?|catalog(?:ue)?|shop|menu|clothes?|clothing|apparel|laptop models?|phone models?|items?",
    "detail": r"(?:product )?details?",
    "cart": r"cart|shopping bag|basket",
    "checkout": r"checkout|check out",
    "search": r"search",
    "contact": r"contact(?: us)?",
    "about": r"about(?: us)?",
    "settings": r"settings?|preferences",
    "profile": r"(?:user )?profile|account",
}

ACTION_PHRASES = {
    "search": r"\bsearch(?:es|ing)?\s+(?:for|through|by|the|our|my|products?|items?)\b",
    "detail": r"\b(?:view|see|open|read)\s+(?:the\s+)?(?:product\s+|item\s+)?details?\b",
    "cart": r"\badd\s+(?:\w+\s+){0,3}to\s+(?:a|the|their|my|your)?\s*(?:cart|bag|basket)\b",
    "checkout": r"\bcheck\s?out\b",
}

_GENERIC_SCREEN_WORDS = {
    "screen", "page", "new", "another", "different", "custom", "any", "kind",
    "application", "app", "mobile", "website",
}


def _custom_page_slug(label):
    label = re.sub(r"['’]s\b", "", label.casefold())
    label = re.sub(r"[^a-z0-9]+", "_", label).strip("_")
    return ("custom_" + label[:32].rstrip("_")) if label else ""


def requested_custom_pages(prompt):
    """Find explicitly named screens that are outside the trained page labels."""
    text = prompt.casefold().replace("’", "'")
    found = []
    for segment in re.split(r"[,;.\n]|\band\b", text):
        if re.search(r"\b(?:each|every|all|these|those)\s+(?:screen|page)|\b(?:screen|page)'s\b", segment):
            continue
        if not re.search(r"\b(?:screen|page)\b", segment):
            continue
        negative = re.search(
            r"\b(?:no|without|exclude|omit|remove|don'?t|do not)\b", segment
        )
        if negative:
            continue
        for match in re.finditer(
            r"(?P<label>[a-z][a-z0-9'&/-]*(?:\s+[a-z][a-z0-9'&/-]*){0,6})\s+(?:screen|page)\b",
            segment,
        ):
            label = match.group("label").strip()
            # Keep only the words after prompt-control phrases.
            # Also drop filler that introduces a screen ("there has to be a ...", "then a ...", "should have a ...").
            label = re.split(
                r"\b(?:with|add|include|including|want|need|needs|create|show|provide|for|give me|be|then|also|"
                r"there|here|is|are|has|have|should|must|plus|make|build|i|we|it|its|too)\b",
                label,
            )[-1].strip()
            label = re.sub(r"^(?:me\s+)?(?:(?:a|an|the|another|one|separate|dedicated)\s+)+", "", label).strip()
            if not label or label in {"a", "an", "the", "me"} or set(label.split()) <= _GENERIC_SCREEN_WORDS:
                continue
            if any(re.fullmatch(aliases, label) for aliases in PAGE_ALIASES.values()):
                continue
            slug = _custom_page_slug(label)
            if slug and slug not in found:
                found.append(slug)
    # List form: "Pages: dog food, cat toys, about us and contact."
    for match in re.finditer(r"\b(?:pages?|screens?|tabs?|sections?)\s*(?::|\s-|include|including)\s*([^.;\n]+)", text):
        for item in re.split(r",|\band\b|/", match.group(1)):
            label = re.sub(r"^(?:a|an|the)\s+", "", item.strip(" '\"")).strip()
            if not label or len(label.split()) > 4 or set(label.split()) <= _GENERIC_SCREEN_WORDS:
                continue
            if any(re.fullmatch(aliases, label) for aliases in PAGE_ALIASES.values()):
                continue
            slug = _custom_page_slug(label)
            if slug and slug not in found:
                found.append(slug)
    # Sign-in mentioned without the word "page": "need login too", "users can sign up".
    if not any(re.search(r"(?:^|_)(?:log_?in|sign_?in|sign_?up|register|registration)(?:_|$)", s.removeprefix("custom_"))
               for s in found):
        login = re.search(r"\b(log ?in|sign ?in|sign ?up|register|registration)\b", text)
        negated = re.search(r"\b(?:no|without|don'?t need|do not need|not need|skip)\s+(?:a\s+|any\s+)?"
                            r"(?:log ?in|sign ?in|sign ?up|register|registration|account)", text)
        if login and not negated:
            found.append("custom_sign_up" if login.group(1).replace(" ", "") in ("signup", "register", "registration")
                         else "custom_login")
    return found


def excluded_pages(prompt):
    text = prompt.casefold().replace("’", "'")
    excluded = set()
    negative = r"(?:no|without|(?:do not|don'?t)\s+(?:want|need|add|include|show|create)|not need|exclude|omit|remove)"
    for page, aliases in PAGE_ALIASES.items():
        target = r"(?:" + aliases + r")"
        if re.search(
            r"\b" + negative + r"\s+(?:a |an |the |any )?" + target + r"\b", text
        ):
            excluded.add(page)
        if re.search(
            r"\b" + target + r"\s+(?:screen |page )?(?:nahi|nahin|mat)\b", text
        ):
            excluded.add(page)
    if "cart" in excluded:
        excluded.add("checkout")
    return excluded


# Screen contract: reconciles model suggestions with requested screens, exclusions and navigation dependencies.
def with_home(pages, prompt):
    """A shop app opens on a home screen (featured items, categories) unless the brief excludes it."""
    if "products" in pages and "home" not in pages and "home" not in excluded_pages(prompt):
        return ["home"] + list(pages)
    return list(pages)


def normalize_pages(pages, prompt):
    excluded = excluded_pages(prompt)
    custom = requested_custom_pages(prompt)
    explicit = [page for page, aliases in PAGE_ALIASES.items()
                if page not in excluded and re.search(r"\b(?:" + aliases + r")\s*(?:screen|page)\b", prompt.casefold())]
    # Match complete items in requested lists, not incidental words inside fields
    # (for example 'contact number' on a doctor page is not a Contact screen).
    for sentence in re.split(r"[.;\n]", prompt.casefold()):
        for item in re.split(r",|\band\b", sentence):
            label = re.split(r"\b(?:with|include|including|add)\b", item)[-1].strip()
            label = re.sub(r"^(?:a|an|the)\s+", "", label)
            label = re.sub(r"\s+(?:screens?|pages?)$", "", label)
            for page, aliases in PAGE_ALIASES.items():
                if page not in excluded and re.fullmatch(aliases, label):
                    explicit.append(page)
    if re.search(r"\buser profile\b", prompt, re.I) and "profile" not in excluded:
        explicit.append("profile")
    explicit = list(dict.fromkeys(explicit))
    listed = len(explicit) + len(custom) >= 2
    # Screens described as things customers do ("search for items", "add them to a cart", "check out") are
    # requested too, but they do not switch the brief into "only the listed screens" mode.
    for page, action in ACTION_PHRASES.items():
        if page not in excluded and page not in explicit and re.search(action, prompt, re.I):
            explicit.append(page)
    if listed:
        pages = explicit + [page for page in pages if page.startswith("custom_")]
    result = [
        page
        for page in dict.fromkeys(pages)
        if (page in CAPABILITIES or re.fullmatch(r"custom_[a-z][a-z0-9_]{0,39}", page)) and page not in excluded
        and not re.match(r"^custom_(?:keep_each|each|every|all|these|those)(?:_|$)", page)
    ]
    # Explicit screens must survive a classifier's incomplete or uncertain labels.
    for page in CAPABILITIES:
        if (
            page not in excluded and (not listed or page in explicit or page in {"cart", "checkout", "detail"})
            and re.search(r"\b(?:" + PAGE_ALIASES[page] + r")\b", prompt.casefold())
            and page not in result
        ):
            result.append(page)
    for page in custom:
        if page not in result:
            result.append(page)
    # A shopping catalogue needs a bag even when a brief lists only top-level screens.
    # Explicit read-only/catalogue-only requests and exclusions take precedence.
    browsing_only = re.search(r"\b(?:read.only|catalog(?:ue)? only|brows(?:e|ing) only|no purchasing|without purchasing)\b", prompt, re.I)
    if "products" in result and "cart" not in excluded and not browsing_only:
        if re.search(r"\b(?:shop|store|buy|purchase|shopping|add.to.(?:cart|bag))\b", prompt, re.I) and "cart" not in result:
            result.append("cart")
    if "checkout" in result and "cart" not in result:
        result.insert(result.index("checkout"), "cart")
    # A bag, checkout or detail screen is unusable without a catalogue to pick items from
    # ("browse cakes, add to cart, checkout" lists no products screen but clearly needs one).
    if "products" not in result and "products" not in excluded and {"cart", "checkout", "detail"} & set(result):
        result.insert(1 if result and result[0] == "home" else 0, "products")
    # Product cards navigate to detail. Preserve that interaction even when the
    # customer calls the catalogue something domain-specific such as clothes or laptop models.
    if "products" in result and "detail" not in result and "detail" not in excluded:
        result.insert(result.index("products") + 1, "detail")
    if not result:
        result = [next((page for page in CAPABILITIES if page not in excluded), "home")]
    return result
