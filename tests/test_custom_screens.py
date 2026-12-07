import sys
from pathlib import Path
import pytest
from pydantic import ValidationError
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from modules.component_generator.screen_contract import normalize_pages, excluded_pages, requested_custom_pages
from modules.component_generator.custom_screens import complete_custom_screens
from modules.engine.openai_planner import ScreenConfig

def test_mixed_screen_list_does_not_turn_instructions_into_pages():
    prompt = "Create a skincare shop with home, products, product details and cart. Add a doctor information page with fields: doctor name, specialization, clinic and contact number. Add a medical record page with fields: patient name, patient ID, patient condition and skin colour. Add a warranty page with fields: warranty number, coverage and expiry date. Keep each page’s fields separate. Never invent patient information. Do not add settings."
    pages = normalize_pages(["home"], prompt)
    assert pages == ["home", "products", "detail", "cart", "custom_doctor_information", "custom_medical_record", "custom_warranty"]
    configs, requirements = {}, {}
    complete_custom_screens(prompt, pages, configs, requirements)
    assert len(pages) == 7
    assert "Contact number" in requirements["custom_doctor_information"]
    assert "Expiry date" in requirements["custom_warranty"]

PROMPT = "Create me a makeup application with homescreen, menu screen, user profile, and dont add settings. Give me a screen where there is a medical record that the doctor gave to the patient, it should include patient name, patient id, patient condition, skin colour"


def test_requested_custom_form_has_local_save_behavior():
    pages = ["custom_warranty"]
    configs, requirements = {}, {}
    complete_custom_screens("Add a warranty page with fields: warranty number, expiry date and allow editing and save on this device.", pages, configs, requirements)
    assert configs["custom_warranty"]["interaction"] == "form"
    assert "save the record on this device" in requirements["custom_warranty"]
    assert all(not field["value"] for section in configs["custom_warranty"]["sections"] for field in section["fields"])


def test_readonly_custom_record_does_not_become_form():
    pages = ["custom_medical_record"]
    configs, requirements = {}, {}
    complete_custom_screens("Add a read-only medical record page with patient name and patient ID. Do not invent data.", pages, configs, requirements)
    assert configs["custom_medical_record"]["interaction"] == "information"
    assert "read-only" in requirements["custom_medical_record"]


@pytest.mark.parametrize("exclusion", ["dont add settings", "don't include settings", "do not show settings", "without settings"])
def test_exclusions(exclusion):
    assert "settings" in excluded_pages(exclusion)
    assert "settings" not in normalize_pages(["home", "settings"], exclusion)


def test_exact_customer_request_gets_fields_and_no_extra_commerce_pages():
    pages = normalize_pages(["home", "products", "cart", "checkout", "settings"], PROMPT)
    configs, requirements = {}, {}
    complete_custom_screens(PROMPT, pages, configs, requirements)
    assert set(pages) == {"home", "products", "detail", "profile", "custom_medical_record"}
    screen = ScreenConfig.model_validate(configs["custom_medical_record"])
    assert {f.label for s in screen.sections for f in s.fields} == {"Patient name", "Patient ID", "Patient condition", "Skin colour"}
    assert all(f.value == "" for s in screen.sections for f in s.fields)
    assert "Patient ID" in requirements[screen.page]


def test_arbitrary_information_screen_and_missing_structure():
    page = "custom_warranty"
    config = ScreenConfig(page=page, title="Warranty", sections=[{"title": "Coverage", "fields": [{"label": "Expiry date"}]}])
    requirements = {}
    complete_custom_screens("Show warranty information", [page], {page: config.model_dump()}, requirements)
    assert "Expiry date" in requirements[page]
    generated = {}
    complete_custom_screens("Show warranty", [page], generated, {})
    assert generated[page]["sections"]
    with pytest.raises(ValidationError):
        ScreenConfig(page="../../escape")


def test_unknown_requested_screens_are_discovered_and_configured():
    prompt = (
        "Create a laptop shop with homepage screen, laptop models screen, "
        "and a warranty page. Do not add settings."
    )
    assert requested_custom_pages(prompt) == ["custom_warranty"]
    pages = normalize_pages(["home", "products", "settings"], prompt)
    configs, requirements = {}, {}
    complete_custom_screens(prompt, pages, configs, requirements)
    assert pages == ["home", "products", "detail", "custom_warranty", "cart"]
    assert "Warranty number" in requirements["custom_warranty"]
    assert "custom_laptop_models" not in configs


def test_single_unknown_screen_uses_explicit_requested_fields():
    prompt = "Add a doctor information page that should include doctor name, clinic, phone number and availability."
    pages = normalize_pages(["home"], prompt)
    configs, requirements = {}, {}
    complete_custom_screens(prompt, pages, configs, requirements)
    fields = [field["label"] for section in configs["custom_doctor_information"]["sections"] for field in section["fields"]]
    assert fields == ["Doctor name", "Clinic", "Phone number", "Availability"]
    assert "Doctor name" in requirements["custom_doctor_information"]


def test_shopping_actions_survive_top_level_screen_list():
    pages = normalize_pages(["home"], "Build a shop with home screen and clothes screen. Include cart and checkout.")
    assert {"products", "detail", "cart", "checkout"} <= set(pages)
    excluded = normalize_pages(["home"], "Build a shop with home screen and clothes screen without cart.")
    assert "cart" not in excluded
    assert "checkout" not in excluded


def test_custom_fields_stay_with_their_screen():
    prompt = "Add a warranty page with fields: serial number, expiry date. Add an invoice page with fields: invoice number, total."
    pages = requested_custom_pages(prompt)
    configs = {}
    complete_custom_screens(prompt, pages, configs, {})
    warranty = [f["label"] for s in configs["custom_warranty"]["sections"] for f in s["fields"]]
    invoice = [f["label"] for s in configs["custom_invoice"]["sections"] for f in s["fields"]]
    assert warranty == ["Serial number", "Expiry date"]
    assert invoice == ["Invoice number", "Total"]


CROCHET = ('Create me an app called "Crochet Haven" where there is crochet for sale, there has to be a crochet flowers page '
           'where there are flowers only, then a special crochet page, a settings, menu, and a homepage with top selling '
           'crochet. The app should have a shopping cart option and the crochet flower section should have "rose", '
           '"sunflower", "lily" crochet options only. For the special crochet add "batman crochet", "superman crochet", '
           '"pokemon crochet". I need a login page for the application too')


def test_filler_words_do_not_become_page_names():
    assert requested_custom_pages(CROCHET) == ["custom_crochet_flowers", "custom_special_crochet", "custom_login"]


def test_named_items_make_collection_and_login_screens():
    from modules.component_generator.custom_screens import collection_products
    pages = normalize_pages(["home"], CROCHET)
    products = collection_products(CROCHET, pages, [], "flowers")
    assert [(p["name"], p["category"]) for p in products] == [
        ("Rose", "Crochet Flowers"), ("Sunflower", "Crochet Flowers"), ("Lily", "Crochet Flowers"),
        ("Batman crochet", "Special Crochet"), ("Superman crochet", "Special Crochet"), ("Pokemon crochet", "Special Crochet")]
    configs, requirements = {}, {}
    complete_custom_screens(CROCHET, pages, configs, requirements)
    assert configs["custom_crochet_flowers"]["interaction"] == "collection"
    assert configs["custom_crochet_flowers"]["category"] == "Crochet Flowers"
    assert configs["custom_login"]["interaction"] == "login"
    assert [f["label"] for f in configs["custom_login"]["sections"][0]["fields"]] == ["Email", "Password"]
    for page in ("custom_crochet_flowers", "custom_login"):
        ScreenConfig.model_validate(configs[page])

VARIED = [
    ('Build a toy store app. I want a kids toys page that sells teddy bears, lego sets and puzzles, plus a board games '
     'page with "chess", "monopoly" and "scrabble". Add a sign up page and a cart.',
     {"custom_kids_toys": ["Teddy bears", "Lego sets", "Puzzles"], "custom_board_games": ["Chess", "Monopoly", "Scrabble"]},
     "custom_sign_up"),
    ('Make a bakery app called Sweet Crumbs. There should be a cakes page and a cookies page. The cakes page should have '
     'chocolate cake, red velvet and cheesecake. The cookies page should have oatmeal, choc chip and sugar cookies. Need login too.',
     {"custom_cakes": ["Chocolate cake", "Red velvet", "Cheesecake"], "custom_cookies": ["Oatmeal", "Choc chip", "Sugar cookies"]},
     "custom_login"),
    ('Create a pet shop. Pages: dog food, cat toys, about us, contact. Dog food: "Pedigree", "Royal Canin". '
     'Cat toys: "feather wand", "laser pointer".',
     {"custom_dog_food": ["Pedigree", "Royal Canin"], "custom_cat_toys": ["Feather wand", "Laser pointer"]}, None),
    ('A coffee shop app where customers can order drinks. I want a hot drinks page offering latte, cappuccino and mocha, '
     'and an iced drinks page offering iced latte and cold brew.',
     {"custom_hot_drinks": ["Latte", "Cappuccino", "Mocha"], "custom_iced_drinks": ["Iced latte", "Cold brew"]}, None),
]


@pytest.mark.parametrize("prompt,expected,login", VARIED)
def test_each_collection_screen_gets_only_its_own_items(prompt, expected, login):
    from modules.component_generator.custom_screens import collection_items
    pages = normalize_pages(["home"], prompt)
    for page, items in expected.items():
        assert page in pages
        assert collection_items(prompt, page, pages) == items
    configs, requirements = {}, {}
    complete_custom_screens(prompt, pages, configs, requirements)
    assert {"home", "detail", "cart"} <= set(pages)
    assert all(configs[p]["interaction"] == "collection" for p in expected)
    if login:
        assert configs[login]["interaction"] == "login"


def test_category_screen_without_items_gets_products_and_booking_is_a_form():
    from modules.component_generator.custom_screens import collection_products
    prompt = "Shoe store app with a sneakers page, a formal shoes page and a register page. No settings."
    pages = normalize_pages(["home"], prompt)
    products = collection_products(prompt, pages, [], "clothing")
    assert any(p["category"] == "Sneakers" for p in products)
    clinic = "Create a clinic app with a doctor information page with fields: doctor name, specialization and contact number, and a booking page."
    pages = normalize_pages(["home"], clinic)
    configs, requirements = {}, {}
    complete_custom_screens(clinic, pages, configs, requirements)
    assert [f["label"] for f in configs["custom_doctor_information"]["sections"][0]["fields"]] == ["Doctor name", "Specialization", "Contact number"]
    assert configs["custom_booking"]["interaction"] == "form"