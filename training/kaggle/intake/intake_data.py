"""English intake dataset: spec sampling, generator/judge prompts, cleaning and splits.

Pure Python (no ML dependencies) so it can be unit-tested locally and embedded in the
Kaggle notebook. Labels come from the sampled spec, never from the generator LLM; the
judge LLM is only used to *reject* briefs whose text does not express their spec.
"""
import hashlib
import json
import random
import re

# Must match backend/modules/engine/domain.py (LABELS order is saved to labels.json).
BUSINESSES = ["clothing", "food", "flowers", "electronics", "accessories", "furniture",
              "beauty", "books", "repair", "jewellery", "services"]
PAGES = ["home", "products", "detail", "cart", "checkout", "contact", "about", "search",
         "settings", "profile"]
FEATURES = ["catalog", "cart", "checkout", "search", "contact", "about", "settings", "profile"]
STYLES = ["minimal", "luxury", "playful"]
LABELS = ([f"business:{x}" for x in BUSINESSES] + [f"page:{x}" for x in PAGES]
          + [f"feature:{x}" for x in FEATURES] + [f"style:{x}" for x in STYLES])
DEFAULT_PAGES = ["home", "products", "detail"]

# (niche, example products/services). Niches are also the unit for the held-out test split.
NICHES = {
    "clothing": [
        ("streetwear brand", "oversized hoodies, graphic tees, cargo pants"),
        ("women's fashion boutique", "dresses, blouses, skirts"),
        ("kids clothing store", "baby rompers, school uniforms, kids jackets"),
        ("menswear shop", "suits, dress shirts, chinos"),
        ("modest fashion label", "abayas, maxi dresses, hijabs"),
        ("sportswear store", "running shorts, compression tops, track jackets"),
        ("vintage clothing reseller", "thrifted denim jackets, retro sweaters"),
        ("ethnic wear store", "embroidered kurtas, lawn suits, shalwar kameez"),
        ("plus-size fashion brand", "plus-size jeans, tunics, wrap dresses"),
        ("sustainable apparel brand", "organic cotton basics, linen shirts"),
        ("lingerie and sleepwear shop", "pajama sets, robes, loungewear"),
        ("winter wear outlet", "puffer jackets, wool coats, thermal layers"),
    ],
    "food": [
        ("burger restaurant", "smash burgers, fries, milkshakes"),
        ("home bakery", "custom cakes, cupcakes, cookies"),
        ("pizza place", "wood-fired pizzas, garlic bread, wings"),
        ("healthy meal prep service", "salad bowls, protein meals, smoothies"),
        ("desi food restaurant", "biryani, karahi, nihari"),
        ("coffee shop", "lattes, cold brew, croissants"),
        ("sushi bar", "maki rolls, sashimi, ramen"),
        ("organic grocery store", "fresh vegetables, dairy, whole grains"),
        ("dessert parlour", "ice cream, waffles, brownies"),
        ("cloud kitchen", "wraps, rice bowls, combo meals"),
        ("bbq takeaway", "grilled kebabs, tikka, naan"),
        ("juice bar", "fresh juices, acai bowls, detox shots"),
    ],
    "flowers": [
        ("florist", "rose bouquets, flower boxes, wedding arrangements"),
        ("online flower delivery", "same-day bouquets, sympathy wreaths"),
        ("wedding floral studio", "bridal bouquets, stage decor, garlands"),
        ("dried flower shop", "dried pampas, preserved roses"),
        ("flower subscription service", "weekly seasonal bouquets"),
        ("gift and flower shop", "flowers with chocolates, balloon bundles"),
        ("tulip and lily boutique", "tulip bunches, lily arrangements"),
        ("event florist", "centerpieces, floral arches, table runners"),
    ],
    "electronics": [
        ("mobile phone shop", "smartphones, chargers, earbuds"),
        ("laptop store", "gaming laptops, ultrabooks, docking stations"),
        ("gaming gear store", "consoles, controllers, gaming headsets"),
        ("smart home store", "smart bulbs, security cameras, smart plugs"),
        ("camera shop", "mirrorless cameras, lenses, tripods"),
        ("home appliance store", "air fryers, microwaves, washing machines"),
        ("computer parts shop", "graphics cards, SSDs, motherboards"),
        ("audio equipment store", "speakers, headphones, soundbars"),
        ("refurbished electronics seller", "refurbished phones and tablets"),
        ("wearables shop", "smartwatches, fitness trackers"),
    ],
    "accessories": [
        ("handbag brand", "tote bags, clutches, crossbody bags"),
        ("leather goods shop", "wallets, belts, card holders"),
        ("watch store", "analog watches, watch straps"),
        ("sunglasses brand", "polarized sunglasses, blue-light glasses"),
        ("phone accessories shop", "phone cases, screen protectors, pop sockets"),
        ("hair accessories store", "scrunchies, hair clips, headbands"),
        ("footwear store", "sneakers, sandals, formal shoes"),
        ("travel gear brand", "backpacks, luggage, travel organizers"),
        ("hat and cap store", "baseball caps, beanies, bucket hats"),
        ("scarves and shawls shop", "pashmina shawls, silk scarves"),
    ],
    "furniture": [
        ("modern furniture store", "sofas, coffee tables, accent chairs"),
        ("office furniture supplier", "ergonomic chairs, standing desks"),
        ("handcrafted wood furniture", "dining tables, solid wood beds"),
        ("home decor shop", "rugs, lamps, wall art"),
        ("outdoor furniture brand", "patio sets, garden loungers"),
        ("kids furniture store", "bunk beds, study desks, toy storage"),
        ("mattress and bedding store", "mattresses, pillows, duvets"),
        ("budget flat-pack furniture", "bookshelves, wardrobes, TV units"),
        ("antique furniture dealer", "vintage cabinets, restored armchairs"),
    ],
    "beauty": [
        ("skincare brand", "serums, moisturizers, sunscreen"),
        ("makeup store", "lipsticks, foundation, eyeshadow palettes"),
        ("organic cosmetics shop", "natural soaps, herbal oils"),
        ("perfume shop", "eau de parfum, attars, body mists"),
        ("haircare brand", "shampoos, hair masks, hair oils"),
        ("men's grooming store", "beard oil, razors, face wash"),
        ("nail care shop", "nail polish, press-on nails, nail kits"),
        ("k-beauty importer", "sheet masks, essences, cushion compacts"),
        ("bath and body shop", "body scrubs, bath bombs, lotions"),
    ],
    "books": [
        ("independent bookstore", "novels, biographies, poetry"),
        ("children's book shop", "picture books, early readers"),
        ("textbook seller", "university textbooks, exam guides"),
        ("used book marketplace", "second-hand paperbacks, rare editions"),
        ("comic and manga store", "manga volumes, graphic novels"),
        ("islamic book store", "Quran copies, tafsir, hadith books"),
        ("stationery and book shop", "notebooks, pens, planners, books"),
        ("ebook and audiobook store", "ebooks, audiobooks"),
    ],
    "repair": [
        ("phone repair shop", "screen replacement, battery replacement"),
        ("laptop repair service", "keyboard repair, data recovery"),
        ("appliance repair service", "AC repair, fridge repair, washing machine repair"),
        ("car repair garage", "oil change, brake repair, diagnostics"),
        ("watch repair shop", "battery change, strap repair, servicing"),
        ("bike repair shop", "tune-ups, tyre fixes, chain replacement"),
        ("shoe repair cobbler", "resoling, heel repair, polishing"),
        ("game console repair", "HDMI port repair, controller fixes"),
    ],
    "jewellery": [
        ("gold jewellery store", "gold rings, bangles, necklaces"),
        ("handmade jewellery brand", "beaded bracelets, resin earrings"),
        ("bridal jewellery shop", "bridal sets, maang tikka, chokers"),
        ("silver jewellery store", "sterling silver rings, anklets"),
        ("diamond jeweller", "engagement rings, diamond studs"),
        ("fashion jewellery brand", "statement earrings, layered necklaces"),
        ("men's jewellery shop", "chains, signet rings, cufflinks"),
        ("gemstone jewellery seller", "emerald pendants, ruby rings"),
    ],
    "services": [
        ("barber shop", "haircuts, beard trims, hot towel shaves"),
        ("home cleaning service", "deep cleaning, sofa cleaning"),
        ("tutoring service", "math tutoring, exam prep sessions"),
        ("photography studio", "portrait shoots, event photography"),
        ("fitness trainer", "personal training, online coaching plans"),
        ("laundry and dry cleaning", "wash and fold, dry cleaning, ironing"),
        ("salon and spa booking", "facials, massages, manicures"),
        ("pet grooming service", "dog grooming, nail trimming"),
        ("event planning agency", "birthday planning, wedding planning"),
        ("plumbing and electrician service", "leak fixes, wiring, installations"),
        ("car wash service", "exterior wash, interior detailing"),
        ("medical clinic appointments", "doctor consultations, lab tests"),
    ],
}
# Out-of-scope businesses get no business label so the model learns to abstain.
OUT_OF_SCOPE = [
    ("pet supplies store", "dog food, cat litter, pet toys"),
    ("toy store", "board games, action figures, puzzles"),
    ("sports equipment shop", "cricket bats, footballs, gym weights"),
    ("auto parts store", "brake pads, car batteries, filters"),
    ("musical instrument shop", "guitars, keyboards, drum kits"),
    ("hardware and tools store", "drills, paint, plumbing supplies"),
    ("pharmacy", "medicines, vitamins, first-aid kits"),
    ("art supplies shop", "acrylic paints, canvases, brushes"),
]

# How each screen can be conveyed without naming it.
PAGE_IMPLICIT = {
    "home": "a landing/start screen that welcomes users and highlights featured items or offers",
    "products": "a way to browse the full range of items or services in a list or grid",
    "detail": "seeing full information about a single item (photos, description, price, options)",
    "cart": "collecting chosen items in a bag/basket and adjusting quantities before buying",
    "checkout": "entering delivery address and payment details to place the order",
    "contact": "a way to reach the business (phone, WhatsApp, email, map, opening hours)",
    "about": "telling the story, mission or team behind the business",
    "search": "finding a specific item quickly by typing a name or keyword",
    "settings": "changing app preferences such as notifications, theme or language",
    "profile": "a personal account area with the user's details, saved addresses or order history",
}
PAGE_PROB = {"home": .85, "products": .9, "detail": .75, "cart": .6, "contact": .45,
             "about": .4, "search": .4, "settings": .15, "profile": .25}
STYLE_CUES = {
    "minimal": ["minimal", "clean", "simple and uncluttered", "lots of white space", "understated"],
    "luxury": ["luxury", "premium", "elegant", "high-end", "sophisticated, gold and black accents"],
    "playful": ["playful", "fun", "colorful", "bubbly and cheerful", "vibrant and youthful"],
}
PERSONAS = ["a small shop owner", "a startup founder", "a freelancer writing for a client",
            "a marketing manager", "a university student building a project", "a non-technical person",
            "a product manager", "a developer writing a quick spec", "a family business owner"]
FORMATS = ["one paragraph", "two short paragraphs", "a bullet list", "a casual chat message",
           "a formal email to a developer", "a single sentence", "a numbered requirements list",
           "a short message followed by a few bullet points"]
LENGTHS = [("very short", 8, 40), ("short", 30, 80), ("medium", 70, 150), ("long", 140, 260)]
LENGTH_WEIGHTS = [.15, .35, .35, .15]
LOCATIONS = ["Lahore", "Karachi", "Islamabad", "Dubai", "London", "Toronto", "New York", "Sydney",
             "Manchester", "Riyadh", "Kuala Lumpur", "Chicago", "a small town", None, None, None]
MODES = [("vague", .18), ("explicit", .34), ("implicit", .26), ("mixed", .22)]


def _pick(rng, weighted):
    return rng.choices([w[0] for w in weighted], [w[1] for w in weighted])[0]


def sample_spec(rng, idx):
    in_scope = rng.random() > .06
    if in_scope:
        business = rng.choice(BUSINESSES)
        niche, products = rng.choice(NICHES[business])
    else:
        business = None
        niche, products = rng.choice(OUT_OF_SCOPE)
    mode = _pick(rng, MODES)
    if mode == "vague":
        pages, negated = list(DEFAULT_PAGES), []
    else:
        pages = [p for p, prob in PAGE_PROB.items() if rng.random() < prob]
        if "cart" in pages and rng.random() < .8:
            pages.append("checkout")
        if "checkout" in pages and "cart" not in pages:
            pages.append("cart")
        while len(pages) < 2:
            extra = rng.choice([p for p in PAGES if p not in pages and p != "checkout"])
            pages.append(extra)
        pages = [p for p in PAGES if p in pages]
        others = [p for p in PAGES if p not in pages and p not in ("home", "detail")]
        negated = rng.sample(others, k=min(len(others), rng.choice([1, 1, 2]))) if others and rng.random() < .25 else []
    style = rng.choice(STYLES) if rng.random() < .7 else None
    length = rng.choices(LENGTHS, LENGTH_WEIGHTS)[0]
    fmt = rng.choice(FORMATS)
    if length[0] == "very short":
        fmt = rng.choice(["a single sentence", "a casual chat message"])
    if mode == "explicit" and len(pages) > 5 and length[0] == "very short":
        length = LENGTHS[1]
    return {
        "id": f"intake-{idx:06d}", "business": business, "niche": niche, "products": products,
        "business_named": rng.random() < .5, "mode": mode, "pages": pages, "negated": negated,
        "style": style, "style_named": rng.random() < .5,
        "style_cue": rng.choice(STYLE_CUES[style]) if style else None,
        "persona": rng.choice(PERSONAS), "format": fmt, "length": length[0],
        "min_words": length[1], "max_words": length[2], "location": rng.choice(LOCATIONS),
        "brand_name": rng.random() < .45, "casual_typos": rng.random() < .12,
    }


def sample_specs(n, seed=42):
    rng = random.Random(seed)
    return [sample_spec(rng, i) for i in range(n)]


def labels_for(spec):
    out = set()
    if spec["business"]:
        out.add(f"business:{spec['business']}")
    for p in spec["pages"]:
        out.add(f"page:{p}")
    if {"products", "detail"} & set(spec["pages"]):
        out.add("feature:catalog")
    for p in spec["pages"]:
        if p in FEATURES:
            out.add(f"feature:{p}")
    if spec["style"]:
        out.add(f"style:{spec['style']}")
    return [label for label in LABELS if label in out]


GEN_SYSTEM = ("You write realistic requests that real people type into an AI tool that builds mobile "
              "shopping and business apps. Write in natural English. Output ONLY the request text: "
              "no title, no preamble, no quotes, no explanation.")


def generation_prompt(spec):
    lines = [f"Write a request from {spec['persona']} who wants a mobile app for their {spec['niche']} "
             f"(they offer things like {spec['products']})."]
    if spec["business_named"]:
        lines.append("Mention what kind of business it is.")
    else:
        lines.append("Do not state the business category directly; make it clear only through the products or services.")
    if spec["location"]:
        lines.append(f"The business is based in {spec['location']}.")
    if spec["brand_name"]:
        lines.append("Invent a believable brand name and use it.")
    if spec["mode"] == "vague":
        lines.append("Keep it high level: describe the business, its customers and what they offer. Do NOT mention "
                     "any specific screens or features (no ordering, cart, payment, search, contact, about, "
                     "accounts, settings).")
    else:
        names = ", ".join(spec["pages"])
        if spec["mode"] == "explicit":
            lines.append(f"The app needs exactly these screens, and the request must name each of them: {names}.")
        elif spec["mode"] == "implicit":
            lines.append("The app needs exactly the screens below. Do NOT use the screen names; instead describe "
                         "what users need to do so each one is clearly implied:")
            lines += [f"- {PAGE_IMPLICIT[p]}" for p in spec["pages"]]
        else:
            lines.append(f"The app needs exactly these screens: {names}. Name some of them directly and describe "
                         "the others by what users do there:")
            lines += [f"- {p}: {PAGE_IMPLICIT[p]}" for p in spec["pages"]]
        lines.append("Do not mention or imply any other screens or features beyond these.")
    if spec["negated"]:
        lines.append("Explicitly say they do NOT want: " + ", ".join(f"a {p} screen" for p in spec["negated"]) + ".")
    if spec["style"]:
        if spec["style_named"]:
            cue = "" if spec["style_cue"] == spec["style"] else f" ({spec['style_cue']})"
            lines.append(f"Say the app should look {spec['style']}{cue}.")
        else:
            lines.append(f"Describe the desired look as '{spec['style_cue']}' in your own words, without using the word '{spec['style']}'.")
    else:
        lines.append("Do not say anything about the visual style, colors or look of the app.")
    lines.append(f"Format: {spec['format']}. Length: {spec['length']} ({spec['min_words']}-{spec['max_words']} words).")
    if spec["casual_typos"]:
        lines.append("Write casually with a couple of natural typos and little punctuation.")
    return "\n".join(lines)


JUDGE_SYSTEM = "You label app requests. Reply with a single JSON object and nothing else."


def judge_prompt(text):
    pages = "\n".join(f"- {p}: {PAGE_IMPLICIT[p]}" for p in PAGES)
    return f"""Read the app request and label it.

Business categories: {", ".join(BUSINESSES)}. Notes: beauty = cosmetics/skincare/perfume products; services = appointment or on-site services (barber, cleaning, tutoring, spa booking, clinic); repair = fixing devices, cars or items; accessories = bags, wallets, watches, eyewear, shoes, hats. Use "none" if the business fits none of them.

Screens (include a screen only if the request names it or clearly needs what it does):
{pages}

Visual style: minimal, luxury, playful, or "none" if the request says nothing about the look.

Request:
\"\"\"{text}\"\"\"

Reply as JSON: {{"business": "...", "pages": ["..."], "rejected_pages": ["..."], "style": "..."}}
"rejected_pages" lists screens the request explicitly says it does not want."""


_PREAMBLE = re.compile(r"^(?:(?:sure|certainly|of course|absolutely)\b[^\n:]*?(?:[:!.,]\s*|\s+(?=here)))?"
                       r"(?:here(?:'s| is)\b[^\n:]*:\s*)?", re.I)


def clean_generation(text):
    text = text.strip()
    text = _PREAMBLE.sub("", text).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return text


def check_generation(spec, text):
    """Cheap lexical rejection before the judge. Returns a reason string or None."""
    words = len(text.split())
    if words < max(5, spec["min_words"] * .5) or words > spec["max_words"] * 1.6:
        return "length"
    low = text.casefold()
    if any(marker in low for marker in ("as an ai", "word count", "here is the request", "screens:")):
        return "meta"
    if spec["business"] is None:
        return None
    if spec["style"] is None and re.search(r"\b(minimal(ist)?|luxur(y|ious)|playful)\b", low):
        return "style_leak"
    if spec["style"] and not spec["style_named"] and spec["style"] in low:
        return "style_named"
    return None


def parse_judge(text):
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    pages = [p for p in data.get("pages") or [] if p in PAGES]
    rejected = [p for p in data.get("rejected_pages") or [] if p in PAGES]
    business = str(data.get("business") or "none").strip().lower()
    style = str(data.get("style") or "none").strip().lower()
    return {"business": business if business in BUSINESSES else None, "pages": pages,
            "rejected_pages": rejected, "style": style if style in STYLES else None}


def judge_agrees(spec, verdict):
    if verdict is None or verdict["business"] != spec["business"] or verdict["style"] != spec["style"]:
        return False
    if set(verdict["pages"]) & set(spec["negated"]):
        return False
    if spec["mode"] == "vague":
        return set(verdict["pages"]) <= set(DEFAULT_PAGES)
    # 'home' is rarely stated explicitly, so it is ignored in the comparison.
    want, got = set(spec["pages"]) - {"home"}, set(verdict["pages"]) - {"home"}
    if not want:
        return True
    return len(want & got) / len(want | got) >= .75


def normalized_key(text):
    return hashlib.sha1(re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip().encode()).hexdigest()


def assign_splits(rows, seed=42, test_niche_fraction=.12, validation_fraction=.06):
    """Hold out whole niches for test (unseen-niche generalisation) plus a random validation split."""
    rng = random.Random(seed)
    test_niches = set()
    for business, niches in list(NICHES.items()) + [("none", OUT_OF_SCOPE)]:
        names = [n for n, _ in niches]
        k = max(1, round(len(names) * test_niche_fraction))
        test_niches.update(rng.sample(names, k))
    for row in rows:
        if row["niche"] in test_niches:
            row["split"] = "test"
        else:
            row["split"] = "validation" if rng.random() < validation_fraction else "train"
    return rows, sorted(test_niches)
