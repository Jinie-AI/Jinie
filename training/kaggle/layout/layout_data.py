"""RICO -> Jinie layout dataset: business mapping, page type, geometric layout label, colour style.

Independence matters: the layout LABEL comes only from screen geometry; the model INPUTS
(business, page, style) come from app metadata, screen text/components and screenshot pixels.
So the model learns how real apps of a kind are laid out, not a rule we wrote.
"""
import re

LAYOUTS = ["grid", "cards", "editorial"]
SCREEN_W, SCREEN_H = 1440, 2560

# Ordered: first match wins. Matched against Play Store name + package name.
BUSINESS_KEYWORDS = [
    ("flowers", r"flower|florist|floral|bouquet|bloom"),
    ("jewellery", r"jewel|jewelry|jewellery|diamond|gold ?smith|ring shop"),
    ("repair", r"repair|mechanic|fixit|fix ?it|handyman|garage|auto ?service"),
    ("electronics", r"electronic|gadget|best ?buy|newegg|camera|laptop|computer|tech ?store|mobile ?shop|appliance"),
    ("furniture", r"furniture|ikea|wayfair|sofa|decor|home ?depot|interior|mattress|overstock"),
    ("beauty", r"beauty|cosmetic|makeup|make-up|sephora|ulta|skincare|skin ?care|perfume|fragrance|nail|lipstick"),
    ("books", r"\bbook|novel|kindle|reading|library|comic|manga|audible|ebook|wattpad"),
    ("accessories", r"\bbag|handbag|wallet|watch|sunglass|eyewear|shoe|sneaker|footwear|accessor|luggage"),
    ("clothing", r"fashion|cloth|apparel|wear\b|dress|boutique|outfit|shopstyle|zara|h&m|uniqlo|forever ?21|shein|asos|myntra|zalando|nordstrom|gap\b|old ?navy|\btees?\b|jeans"),
    ("food", r"food|pizza|burger|restaurant|recipe|eat|grocery|delivery|cafe|coffee|bakery|kitchen|menu|sushi|meal|starbucks|domino|mcdonald|subway|kfc|dunkin|chef"),
    ("services", r"salon|barber|booking|appointment|clean|laundry|tutor|spa\b|massage|plumb|taxi|services?\b|wash"),
]
CATEGORY_DEFAULT = {"Food & Drink": "food", "Beauty": "beauty"}
ALLOWED_CATEGORIES = {"Shopping", "Food & Drink", "Beauty", "Books & Reference", "Lifestyle", "House & Home",
                      "Auto & Vehicles", "Business", "Health & Fitness", "Art & Design", "Events", "Travel & Local"}


NOT_COMMERCE = re.compile(r"theme|wallpaper|launcher|keyboard|game|coloring|colouring|editor|selfie|photo|tutorial|"
                         r"calculator|traffic|tattoo|challenge|massager|lock|emoji|sticker|quiz|simulator|maker|"
                         r"guide|tips|ideas|designs \d{4}|hairstyle|braid|workout|diet|prank", re.I)


def map_business(name, package, category):
    """Jinie business for a RICO app; 'other' for apps that are real but outside Jinie's 11 businesses."""
    text = f"{name} {package.replace('.', ' ')}".lower()
    if category not in ALLOWED_CATEGORIES or NOT_COMMERCE.search(name):
        return "other"
    for business, pattern in BUSINESS_KEYWORDS:
        if business == "electronics" and category != "Shopping":
            continue
        if re.search(pattern, text):
            return business
    return CATEGORY_DEFAULT.get(category, "other")


# ---------------------------------------------------------------- semantic tree helpers
def nodes(tree):
    stack = [tree]
    while stack:
        n = stack.pop()
        yield n
        stack.extend(n.get("children") or [])


def area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def visible(b):
    return b and b[2] > b[0] and b[3] > b[1] and b[1] < SCREEN_H and b[0] < SCREEN_W


def texts(tree):
    return " ".join(str(n.get("text") or "") for n in nodes(tree)).lower()


def labels(tree):
    return [n.get("componentLabel") for n in nodes(tree) if n.get("componentLabel")]


ITEM_LABELS = {"Card", "List Item"}


def content_items(tree):
    """Outermost repeated content containers (cards / list items / standalone images) in the content area."""
    out = []

    def visit(n, inside_item, inside_chrome):
        label = n.get("componentLabel")
        b = n.get("bounds")
        chrome = inside_chrome or label in {"Drawer", "Toolbar", "Bottom Navigation", "Modal", "Advertisement",
                                            "Multi-Tab", "Pager Indicator", "On/Off Switch"}
        is_item = not inside_item and not chrome and visible(b) and (
            label in ITEM_LABELS or (label == "Image" and area(b) >= .012 * SCREEN_W * SCREEN_H))
        if is_item:
            out.append(n)
        for c in n.get("children") or []:
            visit(c, inside_item or is_item, chrome)

    visit(tree, False, False)
    return out


def has_image(n, min_frac=0.0):
    return any(m.get("componentLabel") in {"Image", "Background Image"} and visible(m.get("bounds"))
               and area(m["bounds"]) >= min_frac * SCREEN_W * SCREEN_H for m in nodes(n))


def layout_label(tree):
    """grid / cards / editorial from geometry only; None when the screen is none of them."""
    items = [n for n in content_items(tree) if has_image(n)]
    widths = [n["bounds"][2] - n["bounds"][0] for n in items]
    # Hero: a wide, tall image in the upper 60% of the screen.
    hero = 0
    for n in nodes(tree):
        b = n.get("bounds")
        if n.get("componentLabel") in {"Image", "Background Image"} and visible(b) and b[1] < .6 * SCREEN_H:
            if (b[2] - b[0]) >= .85 * SCREEN_W and (b[3] - b[1]) >= .22 * SCREEN_H:
                hero = max(hero, area(b))
    narrow = [n for n, w in zip(items, widths) if w <= .6 * SCREEN_W]
    wide = [n for n, w in zip(items, widths) if w >= .8 * SCREEN_W and (n["bounds"][3] - n["bounds"][1]) >= .12 * SCREEN_H]
    columns = len({round(n["bounds"][0] / (SCREEN_W / 6)) for n in narrow})
    scores = {
        "grid": sum(area(n["bounds"]) for n in narrow) if len(narrow) >= 4 and columns >= 2 else 0,
        "cards": sum(area(n["bounds"]) for n in wide) if len(wide) >= 2 else 0,
        "editorial": hero * 1.5 if hero and len(narrow) < 6 else 0,
    }
    best = max(scores, key=scores.get)
    return best if scores[best] > .15 * SCREEN_W * SCREEN_H else None


PAGE_RULES = [
    ("checkout", r"\b(checkout|check out|place order|payment method|shipping address|card number|billing)\b"),
    ("cart", r"\b(my cart|shopping cart|your cart|basket|shopping bag|my bag|subtotal|cart total)\b"),
    ("detail", r"\b(add to cart|add to bag|buy now|add to basket|order now|book now|in stock|out of stock|reviews?\b)"),
    ("search", r"\b(search results|results for|no results)\b"),
    ("contact", r"\b(contact us|call us|email us|get in touch|opening hours|directions)\b"),
    ("about", r"\b(about us|our story|who we are|our mission)\b"),
    ("profile", r"\b(my account|my orders|order history|sign out|log out|edit profile)\b"),
    ("settings", r"\b(settings|notifications|preferences|language)\b"),
]


def page_type(tree, enrico_topic=None):
    """Infer the Jinie page from text/components (Enrico's human topic takes priority when available)."""
    if enrico_topic:
        mapped = {"gallery": "products", "list": "products", "search": "search", "profile": "profile",
                  "settings": "settings"}.get(enrico_topic)
        if mapped:
            return mapped
        if enrico_topic in {"login", "tutorial", "terms", "modal", "chat", "maps", "camera", "calculator",
                            "mediaplayer", "editor", "dialer", "bare"}:
            return None
    t = texts(tree)
    comps = labels(tree)
    # Login / sign-up / onboarding screens often have hero photos but are not shop pages.
    if (comps.count("Input") >= 1 and re.search(r"\b(log ?in|sign ?in|sign ?up|password|register)\b", t)) or \
            ("Pager Indicator" in comps and re.search(r"\b(skip|get started|next)\b", t)):
        return None
    for page, pattern in PAGE_RULES:
        if re.search(pattern, t):
            if page == "settings" and comps.count("On/Off Switch") + comps.count("Checkbox") < 1:
                continue
            return page
    items = [n for n in content_items(tree) if has_image(n)]
    if comps.count("Input") >= 1 and len(items) >= 3 and re.search(r"search", t):
        return "search"
    if len(items) >= 4:
        return "home" if ("Bottom Navigation" in comps or "Drawer" in comps) and has_image(tree, .15) else "products"
    if has_image(tree, .15) and ("Bottom Navigation" in comps or "Drawer" in comps or "Toolbar" in comps):
        return "home"
    return None


def density(tree):
    n = len(content_items(tree))
    return "compact" if n >= 8 else "spacious" if n <= 3 else "comfortable"


def style_from_pixels(rgb, thresholds):
    """rgb: HxWx3 uint8 numpy array of the screenshot (downscaled). Returns style or None + stats."""
    import numpy as np

    px = rgb.reshape(-1, 3).astype(np.float32)
    lum = (0.2126 * px[:, 0] + 0.7152 * px[:, 1] + 0.0722 * px[:, 2]) / 255
    rg, yb = px[:, 0] - px[:, 1], 0.5 * (px[:, 0] + px[:, 1]) - px[:, 2]
    colorfulness = float(np.sqrt(rg.std() ** 2 + yb.std() ** 2) + 0.3 * np.sqrt(rg.mean() ** 2 + yb.mean() ** 2))
    q = (px // 32).astype(np.int32)
    keys, counts = np.unique(q[:, 0] * 64 + q[:, 1] * 8 + q[:, 2], return_counts=True)
    dom = keys[counts.argmax()]
    bg = np.array([dom // 64, (dom // 8) % 8, dom % 8]) * 32 + 16
    bg_lum = float((0.2126 * bg[0] + 0.7152 * bg[1] + 0.0722 * bg[2]) / 255)
    stats = {"colorfulness": round(colorfulness, 2), "bg_lum": round(bg_lum, 3), "mean_lum": round(float(lum.mean()), 3)}
    return (style_from_stats(stats, thresholds) if thresholds else None), stats


def style_from_stats(stats, thresholds):
    """thresholds: {"playful": high colourfulness cut, "minimal": low colourfulness cut} (dataset percentiles)."""
    if not stats:
        return "neutral"
    if stats["bg_lum"] < .25:
        return "luxury"
    if stats["colorfulness"] >= thresholds["playful"]:
        return "playful"
    if stats["bg_lum"] > .8 and stats["colorfulness"] <= thresholds["minimal"]:
        return "minimal"
    return "neutral"
