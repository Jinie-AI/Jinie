"""Teach the code model Jinie's current ProductCard contract (scripts/validate-product-card.mjs).

The original catalogue ProductCards (training/data/code.jsonl) predate the contract: none renders product.image_url,
product.badge or honours showBadge, so a model trained on them cannot pass the check. This script writes compact,
varied ProductCards that do (layout, palette, radii, spacing, button text and code style vary), validates every one
with the real checker, and mixes them with a replay sample of the earlier training data so the model keeps its
general ability.

    python training/local/productcard_contract.py --base-data D:/Jinie-models/data/code_dataset.jsonl \
        --out D:/Jinie-models/data/contract_dataset.jsonl
"""
import argparse
import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VALIDATOR = ROOT / "scripts/validate-product-card.mjs"
PROPS = "product, primary, dark, onOpen, onAdd, showBadge"

# The compiler's own prompt plus paraphrases. EVAL_PROMPTS are never trained on.
TRAIN_PROMPTS = [
    "Generate a React Native ProductCard with product, primary, dark, onOpen, onAdd props. Export default ProductCard.",
    "Generate a React Native ProductCard with product, primary, dark, onOpen, onAdd, showBadge props. Show the product "
    "photo, badge, name and price, with accessible View and Add to bag buttons. Export default ProductCard.",
    "Create a ProductCard for a React Native shop. It takes product, primary, dark, onOpen, onAdd and showBadge. Show "
    "product.image_url as a photo, product.badge only when showBadge is true, the name, and the price in rupees. The "
    "card opens with a 'View <name>' button and adds to the bag with an 'Add <name> to bag' button that only appears "
    "when onAdd is given. Export default ProductCard.",
    "Build a product card component for an e-commerce React Native app: photo, optional badge, name, Rs. price, a "
    "pressable area labelled 'View' plus the product name that calls onOpen, and an add button labelled 'Add <name> "
    "to bag' that calls onAdd. Support dark mode and a horizontal layout. Export default ProductCard.",
    "Write a React Native ProductCard (props: product, primary, dark, onOpen, onAdd, showBadge, horizontal). Render "
    "the image from product.image_url, hide the badge when showBadge is false, and hide the add button when onAdd is "
    "null. Export default ProductCard.",
    "React Native ProductCard for a store catalogue grid with accessible open and add-to-bag buttons, product image, "
    "badge and price. Export default ProductCard.",
]
EVAL_PROMPTS = [
    "Make a ProductCard component in React Native that shows a product's image, name, price and badge, with buttons "
    "to view it and add it to the bag. Export default ProductCard.",
    "Generate a shop item card called ProductCard for React Native with product, primary, dark, onOpen, onAdd and "
    "showBadge props. Export default ProductCard.",
    "I need a React Native ProductCard: tap to open the product, a primary-coloured add button, optional badge, "
    "photo and price. Export default ProductCard.",
]

PALETTES = [("#ffffff", "#211c2d"), ("#fffdf8", "#1b1a22"), ("#f9fafb", "#111827"), ("#ffffff", "#1f1b2e"),
            ("#fdfcff", "#18151f"), ("#fafaf9", "#1c1917")]
INK = [("#221d32", "#f6f3ff"), ("#111827", "#f9fafb"), ("#1c1917", "#fafaf9"), ("#191522", "#f4f1ff")]
MUTED = [("#7d748c", "#b9b2c9"), ("#6b7280", "#9ca3af"), ("#78716c", "#a8a29e")]
ART = [("#f4effa", "#2c253b"), ("#f3f4f6", "#1f2937"), ("#f5f5f4", "#292524"), ("#f1ece6", "#302a40")]
ADD_TEXT = ["+", "Add", "Add to cart", "+ Add", "Add to bag"]


def card(rng):
    bg, ink, muted, art = rng.choice(PALETTES), rng.choice(INK), rng.choice(MUTED), rng.choice(ART)
    radius, pad, img_h = rng.choice([10, 12, 14, 16, 18, 20]), rng.choice([8, 10, 12, 14]), rng.choice([100, 120, 140, 160])
    add_text = rng.choice(ADD_TEXT)
    category = rng.random() < .6
    rating = rng.random() < .35
    fallback = rng.choice(["product.icon || '✦'", "product.icon || '🛍'", "product.icon"])
    q = rng.choice(["'", '"'])
    S = lambda s: q + s + q  # noqa: E731

    badge_cond = rng.choice(["Boolean(product.badge && showBadge)", "showBadge && product.badge ? ", "showBadge && Boolean(product.badge)"])
    if badge_cond.endswith("? "):
        badge = (f"{{showBadge && product.badge ? <View style={{styles.badge}}><Text style={{[styles.badgeText, "
                 f"{{backgroundColor: primary}}]}}>{{product.badge}}</Text></View> : null}}")
    else:
        badge = (f"{{{badge_cond} && <View style={{[styles.badge, {{backgroundColor: primary}}]}}><Text "
                 f"style={{styles.badgeText}}>{{product.badge}}</Text></View>}}")
    image = (f"{{product.image_url ? <Image source={{{{uri: product.image_url}}}} style={{styles.image}} "
             f"resizeMode={S('cover')} /> : <Text style={{styles.icon}}>{{{fallback}}}</Text>}}")
    price = rng.choice([f"Rs. {{product.price.toLocaleString()}}", f"{{{S('Rs. ')} + product.price.toLocaleString()}}"])
    open_label = rng.choice([f"{{{S('View ')} + product.name}}", "{`View ${product.name}`}"])
    add_label = rng.choice([f"{{{S('Add ')} + product.name + {S(' to bag')}}}", "{`Add ${product.name} to bag`}"])
    add_style = "[styles.add, {backgroundColor: primary}]"
    add_btn = (f"<Pressable accessibilityRole={S('button')} accessibilityLabel={add_label} onPress={{onAdd}} "
               f"style={{{add_style}}}><Text style={{styles.addText}}>{add_text}</Text></Pressable>")
    add = rng.choice([f"{{onAdd && {add_btn}}}", f"{{onAdd ? {add_btn} : null}}"])
    meta = ""
    if category:
        meta += f"<Text style={{[styles.category, {{color: dark ? {S(muted[1])} : {S(muted[0])}}}]}}>{{product.category}}</Text>"
    name = f"<Text numberOfLines={{2}} style={{[styles.name, {{color: dark ? {S(ink[1])} : {S(ink[0])}}}]}}>{{product.name}}</Text>"
    rate = f"{{product.rating ? <Text style={{styles.rating}}>★ {{product.rating}}</Text> : null}}" if rating else ""

    multiline = rng.random() < .5
    nl, i1, i2, i3 = ("\n", "  ", "    ", "      ") if multiline else ("", "", "", "")
    body = (
        f"{i1}return ({nl}"
        f"{i2}<View style={{[styles.card, {{backgroundColor: dark ? {S(bg[1])} : {S(bg[0])}}}, horizontal && styles.row]}}>{nl}"
        f"{i3}<Pressable accessibilityRole={S('button')} accessibilityLabel={open_label} onPress={{onOpen}} "
        f"style={{horizontal ? styles.row : null}}>{nl}"
        f"{i3}  <View style={{[styles.art, horizontal && styles.artSmall, {{backgroundColor: dark ? {S(art[1])} : {S(art[0])}}}]}}>"
        f"{image}{badge}</View>{nl}"
        f"{i3}  <View style={{styles.info}}>{meta}{name}{rate}</View>{nl}"
        f"{i3}</Pressable>{nl}"
        f"{i3}<View style={{styles.bottom}}><Text style={{[styles.price, {{color: primary}}]}}>{price}</Text>{add}</View>{nl}"
        f"{i2}</View>{nl}"
        f"{i1});{nl}"
    )
    styles = {
        "card": f"padding: {pad}, borderRadius: {radius}, borderWidth: 1, borderColor: {S('#88888822')}",
        "row": f"flexDirection: {S('row')}, alignItems: {S('center')}, gap: 12",
        "art": f"height: {img_h}, borderRadius: {max(radius - 4, 6)}, alignItems: {S('center')}, justifyContent: {S('center')}, overflow: {S('hidden')}",
        "artSmall": f"height: 80, width: 80",
        "image": f"width: {S('100%')}, height: {S('100%')}",
        "icon": "fontSize: 48",
        "badge": f"position: {S('absolute')}, top: 6, left: 6, paddingHorizontal: 6, paddingVertical: 2, borderRadius: 6",
        "badgeText": f"color: {S('#ffffff')}, fontSize: 9, fontWeight: {S('800')}",
        "info": "marginTop: 6, flexShrink: 1",
        "name": f"fontSize: {rng.choice([12, 13, 14, 15])}, fontWeight: {S('700')}",
        "price": f"fontSize: 13, fontWeight: {S('800')}",
        "bottom": f"flexDirection: {S('row')}, alignItems: {S('center')}, justifyContent: {S('space-between')}, marginTop: 8",
        "add": f"minHeight: 40, minWidth: 44, paddingHorizontal: 12, borderRadius: {rng.choice([8, 10, 20])}, alignItems: {S('center')}, justifyContent: {S('center')}",
        "addText": f"color: {S('#ffffff')}, fontWeight: {S('700')}",
    }
    if category:
        styles["category"] = f"fontSize: 10, textTransform: {S('uppercase')}, fontWeight: {S('700')}"
    if rating:
        styles["rating"] = f"fontSize: 10, color: {S('#eab308')}"
    sep = ",\n  " if multiline else ", "
    sheet = ("const styles = StyleSheet.create({" + ("\n  " if multiline else "")
             + sep.join(f"{k}: {{{v}}}" for k, v in styles.items()) + ("\n" if multiline else "") + "});")
    signature = rng.choice([
        f"export default function ProductCard({{{PROPS}, horizontal = false}}) {{",
        f"function ProductCard({{{PROPS}, horizontal = false}}) {{",
    ])
    head = (f"import React from {S('react')};\nimport {{View, Text, Pressable, Image, StyleSheet}} from {S('react-native')};\n\n")
    code = head + signature + "\n" + body + "}\n" + ("\nexport default ProductCard;\n" if not signature.startswith("export") else "")
    return code + "\n" + sheet + "\n"


def validate(code):
    with tempfile.NamedTemporaryFile("w", suffix=".jsx", delete=False, encoding="utf-8") as f:
        f.write(code)
    try:
        r = subprocess.run(["node", str(VALIDATOR), f.name], capture_output=True, text=True, timeout=30)
        return r.returncode == 0, r.stdout.strip()
    finally:
        Path(f.name).unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--base-data", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--cards", type=int, default=64)
    p.add_argument("--replay", type=int, default=160)
    p.add_argument("--seed", type=int, default=7)
    args = p.parse_args()
    rng = random.Random(args.seed)
    sys.stdout.reconfigure(encoding="utf-8")

    rows, seen, failed = [], set(), 0
    while len(rows) < args.cards:
        code = card(rng)
        if code in seen:
            continue
        seen.add(code)
        ok, msg = validate(code)
        if not ok:
            failed += 1
            if failed > 20:
                raise SystemExit("too many contract failures, last: " + msg + "\n" + code)
            continue
        i = len(rows)
        rows.append({"id": f"contract-{i:03d}", "source": "jinie-contract", "repo": "jinie/ProductCardContract",
                     "licence": "project", "path": "ProductCard.jsx", "description": TRAIN_PROMPTS[i % len(TRAIN_PROMPTS)],
                     "code": code, "split": "validation" if i % 16 == 15 else "train"})

    base = [json.loads(l) for l in Path(args.base_data).read_text(encoding="utf-8").splitlines() if l.strip()]
    # The old catalogue ProductCards teach the outdated card for the same prompt: leave them out.
    keep = [r for r in base if "ProductCard" not in r["repo"] and "ProductCard" not in r["path"]]
    train = [r for r in keep if r["split"] == "train"]
    val = [r for r in keep if r["split"] == "validation"]
    rng.shuffle(train)
    replay = train[: args.replay] + val[:12]
    out_rows = rows + replay
    rng.shuffle(out_rows)
    Path(args.out).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out_rows), encoding="utf-8")
    Path(args.out).with_name("contract_eval_prompts.json").write_text(json.dumps(
        {"compiler": TRAIN_PROMPTS[0], "held_out": EVAL_PROMPTS}, indent=1))
    print(json.dumps({"contract_cards": len(rows), "rejected_by_validator": failed, "replay": len(replay),
                      "dropped_old_productcards": len(base) - len(keep), "total": len(out_rows)}))
    print("\nSAMPLE:\n" + rows[0]["code"])


if __name__ == "__main__":
    main()
