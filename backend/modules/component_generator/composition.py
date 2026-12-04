"""Validated, serializable screen composition; no model-supplied executable code."""
from typing import Literal
import re
from pydantic import BaseModel, ConfigDict, Field

class Block(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["hero", "search", "categories", "collection", "spotlight", "statement"]
    title: str = Field(default="", max_length=100)
    body: str = Field(default="", max_length=240)
    layout: Literal["grid", "cards", "editorial", "rail", "mosaic"] = "grid"
    reference_component: str = Field(default="", max_length=160)

class Composition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    rationale: str = Field(default="", max_length=400)
    hero_style: Literal["image", "split", "typographic"] = "typographic"
    card_style: Literal["elevated", "outlined", "flat"] = "outlined"
    image_ratio: Literal["portrait", "square", "landscape"] = "square"
    density: Literal["airy", "balanced", "compact"] = "balanced"
    corners: Literal["sharp", "soft", "round"] = "soft"
    category_style: Literal["chips", "tiles"] = "chips"
    blocks: list[Block] = Field(min_length=1, max_length=8)


def requested_layout(prompt):
    text = prompt.casefold()
    for layout, phrases in (
        ("rail", ("carousel", "horizontal collection", "horizontal rail")),
        ("mosaic", ("mosaic", "asymmetric", "lookbook")),
        ("cards", ("compact menu", "menu rows", "list layout")),
    ):
        for phrase in phrases:
            if phrase in text and not re.search(
                r"\b(?:no|without|avoid|exclude|remove|do not use|don't use)\s+(?:a |an |the )?" + re.escape(phrase), text
            ):
                return layout
    return None

# Home-screen copy per business: (hero eyebrow, hero title, featured label, bestseller rail title, statement).
HOME_COPY = {
    "food": ("FRESHLY MADE · ORDER TODAY", "Made fresh,\nmade for you.", "Today's favourite", "Bestsellers", "Baked and prepared fresh every day."),
    "clothing": ("NEW SEASON", "Pieces you'll\nwear on repeat.", "Editor's pick", "Trending now", "Easy returns and exchanges."),
    "electronics": ("LATEST TECH", "Upgrade your\neveryday setup.", "Featured deal", "Top sellers", "Genuine products with warranty."),
    "furniture": ("FOR EVERY ROOM", "Make home feel\nlike you.", "Designer pick", "Popular pieces", "Delivered and assembled at home."),
    "beauty": ("SELF-CARE ESSENTIALS", "Your routine,\nreimagined.", "Cult favourite", "Bestsellers", "Dermatologically tested formulas."),
    "books": ("NEW & NOTABLE", "Find your next\ngreat read.", "Staff pick", "Bestsellers", "Carefully packed, delivered fast."),
    "flowers": ("SAME-DAY DELIVERY", "Fresh flowers for\nevery moment.", "Florist's choice", "Most loved", "Hand-arranged on the day of delivery."),
    "accessories": ("FINISHING TOUCHES", "Details that\nmake the look.", "Featured", "Bestsellers", "Quality you can feel."),
    "jewellery": ("HANDCRAFTED", "Pieces to keep\nforever.", "Signature piece", "Most loved", "Gift boxed with every order."),
    "repair": ("FAST, TRUSTED REPAIRS", "Back to working,\nfast.", "Most booked", "Popular services", "Genuine parts and a service warranty."),
    "services": ("BOOK IN MINUTES", "Expert care,\nwhen it suits you.", "Most booked", "Popular services", "Experienced, friendly professionals."),
}


def default_composition(business, page, layout="grid", prompt=""):
    # Honest deterministic fallback for local-only planning and legacy projects.
    editorial = business in ("flowers", "furniture", "jewellery", "jewelry")
    menu = business in ("restaurant", "food", "bakery")
    eyebrow, hero_title, featured, rail_title, statement = HOME_COPY.get(business, HOME_COPY["clothing"])
    # Home is a storefront (hero, featured item, bestseller rail); the catalogue screen is for browsing.
    kinds = (["hero", "categories", "spotlight", "collection"] if editorial else
             ["hero", "categories", "spotlight", "collection", "statement"] if menu else
             ["hero", "search", "categories", "collection", "spotlight"])
    if page != "home": kinds = ["search", "categories", "collection"]
    text = prompt.casefold()
    layout = requested_layout(prompt) or layout
    if "category-first" in text or "categories first" in text:
        kinds = ["categories", "search", "collection", "hero"] if page == "home" else ["categories", "search", "collection"]

    def block(kind):
        if kind == "hero":
            return Block(kind=kind, title=hero_title, body=eyebrow)
        if kind == "spotlight":
            return Block(kind=kind, title=featured)
        if kind == "statement":
            return Block(kind=kind, title=statement)
        if kind == "collection":
            if page == "home":
                return Block(kind=kind, title=rail_title, layout=requested_layout(prompt) or "rail")
            return Block(kind=kind, title="Explore the collection", layout="cards" if menu and layout == "grid" else layout)
        return Block(kind=kind, layout=layout if layout in ("grid", "cards", "editorial", "rail", "mosaic") else "grid")

    return Composition(hero_style="image" if editorial else "split" if menu else "typographic",
        category_style="tiles" if "category tiles" in text else "chips",
        image_ratio="portrait" if editorial else "landscape" if menu else "square",
        density="airy" if editorial else "compact" if menu else "balanced",
        card_style="flat" if editorial else "outlined",
        rationale="Domain-based local composition. Refine the brief for a custom planned arrangement.",
        blocks=[block(kind) for kind in kinds]).model_dump()

def ground_composition(value, references, prompt=""):
    plan=Composition.model_validate(value).model_dump()
    known={item["name"] for item in references}
    for block in plan["blocks"]:
        if block["reference_component"] not in known:
            block["reference_component"]=""
    if not any(block["kind"]=="collection" for block in plan["blocks"]):
        block=Block(kind="collection",title="Explore the collection").model_dump()
        plan["blocks"]=(plan["blocks"][:7]+[block])
    text = prompt.casefold()
    requested = requested_layout(prompt)
    if requested:
        for block in plan["blocks"]:
            if block["kind"] == "collection":
                block["layout"] = requested
    if "category tiles" in text:
        plan["category_style"] = "tiles"
    return plan
