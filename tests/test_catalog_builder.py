"""Products, photos, screens and colours follow the customer's brief instead of fixed per-business lists."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from modules.component_generator import images
from modules.component_generator.screen_contract import normalize_pages
from modules.engine.catalog_builder import build_products
from modules.engine.theme import brand_design

BAKERY = ("I run a small home bakery called Sweet Crumbs that sells cakes, cupcakes and cookies. I want a cute, playful "
          "app where customers can browse products, search for items, view product details, add them to a cart and "
          "check out with their delivery address. Please also include a contact page with my phone number and an "
          "about page telling our story.")


def names(prompt, business):
    return [p["name"].casefold() for p in build_products(prompt, business)]


def test_products_come_from_what_the_brief_sells():
    items = build_products(BAKERY, "food")
    assert {p["category"] for p in items} == {"Cakes", "Cupcakes", "Cookies"}
    joined = " ".join(p["name"].casefold() for p in items)
    assert "burger" not in joined and "pizza" not in joined and "smartphone" not in joined
    assert all(p["description"] and "craftsmanship" not in p["description"] for p in items)
    assert len({p["name"] for p in items}) == len(items)


def test_different_briefs_give_different_catalogues():
    rings = names("An elegant online store for handmade silver rings and necklaces", "jewellery")
    assert all(("ring" in n or "necklace" in n) for n in rings)
    assert any("garlic bread" == n for n in names("a pizza place with a menu of pizzas, wings and garlic bread", "food"))
    assert any("screen replacement" == n for n in names("An app for my phone repair shop", "repair"))
    assert rings != names("streetwear brand selling oversized hoodies, graphic tees and sneakers", "clothing")


def test_shop_type_and_business_fallbacks():
    assert any("cupcake" in n for n in names("I want an app for my bakery", "food"))
    assert names("Build a store", "electronics")


def test_actions_in_the_brief_become_screens():
    pages = normalize_pages(["products", "contact", "about", "detail", "cart", "checkout"], BAKERY)
    assert {"search", "cart", "checkout", "detail", "contact", "about"} <= set(pages)
    listed = normalize_pages(["home", "products"], "Build a clothing store with cart checkout search about and contact")
    assert {"search", "about", "contact", "cart", "checkout"} <= set(listed)


def test_palette_follows_business_and_style():
    assert brand_design("food", "playful")["primary"] != brand_design("electronics", "minimal")["primary"]
    assert brand_design("jewellery", "luxury")["font"] == "serif"


def test_free_photo_search_picks_relevant_distinct_photos(monkeypatch, tmp_path):
    from modules.utilities import store
    monkeypatch.setattr(store, "DATA", tmp_path)
    monkeypatch.delenv("UNSPLASH_ACCESS_KEY", raising=False)
    monkeypatch.setenv("JINIE_IMAGE_SEARCH", "1")
    monkeypatch.setattr(images, "_image_loads", lambda url: True)
    monkeypatch.setattr(images, "LIBRARY_PATH", None)
    calls = []

    def search(query):
        calls.append(query)
        return [
            {"id": "x1", "title": "Cartoon cake sticker png", "url": "https://example.org/a.jpg", "source": "rawpixel"},
            {"id": "x2", "title": "Chocolate cake slice", "url": "https://example.org/b.jpg", "source": "stocksnap",
             "creator": "Ana", "license": "cc0", "license_version": "1.0", "foreign_landing_url": "https://example.org/p"},
            {"id": "x3", "title": "Red velvet cake photo", "url": "https://example.org/c.jpg", "source": "rawpixel",
             "license": "by", "license_version": "2.0"},
            {"id": "x4", "title": "A man at a table", "url": "https://example.org/d.jpg", "source": "stocksnap"},
        ]
    monkeypatch.setattr(images, "_openverse_search", search)
    spec = {"products": [{"id": "1", "name": "Chocolate fudge cake", "head_noun": "cake", "image_url": ""},
                         {"id": "2", "name": "Red velvet cake", "head_noun": "cake", "image_url": ""}]}
    result = images.assign_product_images(spec)
    assert result["matched"] == 2 and result["provider"].startswith("Openverse")
    urls = [p["image_url"] for p in spec["products"]]
    assert urls[0] == "https://example.org/b.jpg" and urls[1] == "https://example.org/c.jpg"
    assert spec["products"][0]["image_credit"]["license"] == "CC0 1.0"
    # Cached: a second catalogue with the same products makes no new searches.
    calls.clear()
    again = {"products": [{"id": "1", "name": "Chocolate fudge cake", "head_noun": "cake", "image_url": ""}]}
    images.assign_product_images(again)
    assert calls == [] and again["products"][0]["image_url"] == urls[0]


def test_brand_name_from_brief_only_replaces_placeholders():
    from modules.engine.catalog_builder import brand_name
    assert brand_name("A coffee shop called Bean There that sells coffee", "The Everyday Edit") == "Bean There"
    assert brand_name("a bakery called Sweet Crumbs", "Ali Bakes") == "Ali Bakes"
    assert brand_name("A clothing store with a calm feel", "My collection") == "My collection"


def test_about_copy_uses_the_apps_own_details():
    from modules.engine.catalog_builder import about_copy
    copy = about_copy("Sweet Crumbs", "food", build_products(BAKERY, "food"))
    assert copy["story"].startswith("Sweet Crumbs offers cakes, cupcakes and cookies")
    assert "durability" not in copy["promise"]


def test_reviewed_library_entries_without_photo_show_the_icon(monkeypatch, tmp_path):
    from modules.utilities import store
    monkeypatch.setattr(store, "DATA", tmp_path)
    monkeypatch.setenv("JINIE_IMAGE_SEARCH", "0")
    monkeypatch.delenv("UNSPLASH_ACCESS_KEY", raising=False)
    library = tmp_path / "library.json"
    library.write_text('{"battery replacement": {"reviewed": "no-photo"}, "red velvet cake": {"id": "a", '
                       '"image_url": "https://example.org/cake.jpg", "image_credit": {"name": "A"}}}', encoding="utf-8")
    monkeypatch.setattr(images, "LIBRARY_PATH", library)
    spec = {"products": [{"id": "1", "name": "Battery replacement", "image_url": ""},
                         {"id": "2", "name": "Red velvet cake", "image_url": ""}]}
    assert images.assign_product_images(spec)["matched"] == 1
    assert spec["products"][0]["image_url"] == "" and spec["products"][1]["image_url"].endswith("cake.jpg")
