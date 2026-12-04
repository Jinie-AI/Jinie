import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from modules.srs_generator.srs_document import build_srs, srs_markdown
from modules.srs_generator.srs_pdf import generate_srs_pdf

def sample():
    return {"name": "A&B <Shop>", "prompt": "Browse <products> & buy", "revision": 2,
            "requirements": [{"id": "REQ-001", "page": "products", "text": "Browse products", "approved": False}],
            "screen_configs": {"products": {"composition": {"blocks": [{"kind": "search"}, {"kind": "collection"}]}}},
            "nfr": [{"id": "NFR-001", "text": "Keyboard navigation"}]}

def test_shared_document_sections_and_actual_scope():
    doc = build_srs(sample())
    text = srs_markdown(sample())
    for section in doc["sections"]:
        assert section["title"] in text
    titles = [s["title"] for s in doc["sections"]]
    for expected in ("1. Introduction", "2. Overall Description", "3.2 Functional Requirements", "3.3 Use Cases",
                     "3.4 Non-Functional Requirements", "5. Traceability Matrix", "Appendix B. Revision History"):
        assert expected in titles
    assert "PlannedCommerce" in text
    assert "CartItem:" not in text
    assert "Pending review" in text
    assert "Keyboard navigation" in text
    assert "Technology Stack" in text
    fr = next(s for s in doc["sections"] if s["title"] == "3.2 Functional Requirements")["table"]
    assert fr["headers"][:3] == ["ID", "Screen", "Priority"] and "Add to bag" in fr["rows"][0][4]
    assert "| REQ-001 |" in text


def test_user_edits_override_generated_srs():
    p = sample()
    p["requirements"][0].update(priority="Should", acceptance=["Then the shop's own rule holds."])
    p["srs_meta"] = {"purpose": "Custom purpose text.", "users": ["Wholesale buyers"]}
    p["srs_history"] = [{"time": "2026-12-04T10:00:00", "revision": 3, "change": "Edited purpose"}]
    text = srs_markdown(p)
    assert "Custom purpose text." in text and "Wholesale buyers" in text
    assert "Then the shop's own rule holds." in text and "| Should |" in text
    assert "Edited purpose" in text


def test_srs_generators_use_project_scope():
    from modules.srs_generator.non_functional_requirement_generator import generate_non_functional_requirements
    from modules.srs_generator.technology_stack_identifier import identify_technology_stack

    simple = {"pages": ["home"], "features": ["catalog"]}
    stateful = {"pages": ["home", "cart", "profile"], "features": ["catalog", "cart"]}
    assert "AsyncStorage" not in identify_technology_stack(simple)
    assert "AsyncStorage" in identify_technology_stack(stateful)
    simple_categories = {item["category"] for item in generate_non_functional_requirements(simple)}
    stateful_categories = {item["category"] for item in generate_non_functional_requirements(stateful)}
    assert "Reliability" not in simple_categories
    assert {"Reliability", "Security & Privacy"} <= stateful_categories


def test_integrated_traceability_ids_and_engine_reframer():
    from modules.engine.reframer import reframe_input
    from modules.traceability_manager.id_assigner import IDAssigner

    assigner = IDAssigner()
    requirement = assigner.generate_id("", "REQ")
    component = assigner.generate_id(requirement, "CMP")
    assigner.register_link(requirement, component)
    assert requirement == "REQ-001"
    assert component == "REQ-001-CMP-001"
    assert assigner.get_dependencies(requirement) == [component]
    assert reframe_input("  Create a shop app  ")

def test_pdf_handles_user_markup_and_long_content():
    p = sample()
    p["prompt"] *= 300
    pdf = generate_srs_pdf(p)
    assert pdf.startswith(b"%PDF")
    assert len(pdf) > 1000

def test_srs_routes_share_content(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from modules.engine import api
    monkeypatch.setattr(api, "fetch", lambda _: sample())
    app = FastAPI()
    app.include_router(api.router)
    client = TestClient(app)
    for suffix in ("srs.json", "srs.md", "srs.pdf"):
        response = client.get("/api/projects/example/" + suffix)
        assert response.status_code == 200
    assert client.get("/api/projects/example/srs.json").json() == build_srs(sample())


def test_srs_edit_endpoint_saves_and_records_history():
    from test_studio import client, new
    p = new()
    rid = p["requirements"][0]["id"]
    body = {"purpose": "Let regulars pre-order.", "users": ["Regular customers", " "],
            "requirements": [{"id": rid, "priority": "Should", "acceptance": ["Then it works.", ""]}],
            "nfr": [{"id": "NFR-001", "category": "Performance", "text": "Opens within 2 seconds on a mid-range phone."}]}
    saved = client.put(f"/api/projects/{p['id']}/srs", json=body)
    assert saved.status_code == 200, saved.text
    saved = saved.json()
    assert saved["srs_meta"]["users"] == ["Regular customers"]
    assert saved["requirements"][0]["acceptance"] == ["Then it works."] and saved["requirements"][0]["priority"] == "Should"
    assert saved["nfr"][0]["text"].startswith("Opens within") and len(saved["srs_history"]) == 1
    doc = client.get(f"/api/projects/{p['id']}/srs.md").text
    assert "Let regulars pre-order." in doc and "Then it works." in doc
    assert client.put(f"/api/projects/{p['id']}/srs", json={"requirements": [{"id": "REQ-999"}]}).status_code == 422
    # Saving the review keeps the SRS details on requirements.
    reviewed = client.put(f"/api/projects/{p['id']}/review",
                          json={k: saved[k] for k in ["requirements", "design"]} | {"business": saved["spec"]["business"]})
    assert reviewed.status_code == 200 and reviewed.json()["requirements"][0]["priority"] == "Should"
