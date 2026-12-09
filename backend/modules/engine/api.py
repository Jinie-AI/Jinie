from modules.srs_generator.requirement_generator import generate_requirements
from modules.srs_generator.non_functional_requirement_generator import generate_non_functional_requirements
from modules.srs_generator.technology_stack_identifier import identify_technology_stack
from modules.deployment_manager.service import deploy_project, web_status
from modules.logger.events import log, now
from modules.logger.setup import get_logger
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import zipfile
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from modules.engine import models, openai_planner
from modules.utilities import store
from modules.compiler.compiler import bundle, compile_project
from modules.engine.domain import products
from modules.engine.catalog_builder import brand_name, build_products
from modules.engine.theme import brand_design
from modules.component_generator.retrieval import retrieve_for_screens
from modules.component_generator.images import assign_product_images
from modules.component_generator.composition import default_composition
from modules.tester.tester import Tester, requirement_results, test_report_markdown
from modules.component_generator.custom_screens import (align_collection_categories, collection_products,
                                                        complete_custom_screens, has_named_collections)
from modules.srs_generator.srs_document import build_srs, srs_markdown
from modules.component_generator.screen_contract import (
    CAPABILITIES,
    BusinessId,
    PageId,
    excluded_pages,
    normalize_pages,
    with_home,
)

from component_library.retrieverRAG import get_rag_components

from modules.utilities import auth

router = APIRouter(prefix="/api", dependencies=[Depends(auth.authorize_workspace)])
router.include_router(auth.router)
JOBS = {}
BUILD_LOGGER = get_logger("build")




def fetch(pid):
    try:
        p = store.get(pid)
        p["spec"].setdefault("products", products(p["spec"]["business"]))
        return p
    except KeyError:
        raise HTTPException(404, "Project not found")




def mutable(pid):
    p = fetch(pid)
    if p["status"] in ["building", "deploying"]:
        raise HTTPException(409, "Wait for or cancel the active build first.")
    return p


class Design(BaseModel):
    primary: str = Field("#7c5ce0", pattern=r"^#[0-9a-fA-F]{6}$")
    secondary: str = Field("#ede5f7", pattern=r"^#[0-9a-fA-F]{6}$")
    accent: str = Field("#b98849", pattern=r"^#[0-9a-fA-F]{6}$")
    bodyFont: Literal["sans", "serif"] = "sans"
    navigation: Literal["bottom", "top", "sidebar"] = "bottom"
    theme: Literal["light", "dark", "system"] = "light"
    font: Literal["sans", "serif"] = "sans"
    layout: Literal["grid", "editorial", "cards"] = "grid"


class Create(BaseModel):
    use_openai: bool = False
    prompt: str = Field(min_length=8, max_length=12000)
    name: str = Field("My collection", min_length=1, max_length=60)
    reference_text: str = Field("", max_length=24000)
    design: Design = Field(default_factory=Design)


class Requirement(BaseModel):
    id: str
    page: PageId
    text: str = Field(min_length=5, max_length=12000)
    approved: bool = True
    priority: Literal["Must", "Should", "Could"] = "Must"
    acceptance: list[str] = Field(default_factory=list, max_length=12)


class Review(BaseModel):
    requirements: list[Requirement] = Field(min_length=1, max_length=10)
    design: Design
    business: BusinessId = "clothing"
    screen_configs: dict[str, dict] = Field(default_factory=dict)


class Edit(BaseModel):
    content: str = Field(max_length=200000)


class Feedback(BaseModel):
    requirement_id: str
    text: str = Field(min_length=3, max_length=3000)
    rating: int = Field(3, ge=1, le=5)


@router.get("/health")
def health():
    return {
        "status": "ok",
        "models": models.status(),
        "engine": openai_planner.configuration(),
        "deployment_configured": web_status()["ready"],
        "mode": "local single-user workspace",
    }


@router.get("/components/rag")
def rag_search(query: str = "", top_k: int = 5):
    if not query.strip():
        raise HTTPException(400, "Query parameter is required")
    results = get_rag_components(query, top_k)
    return {"query": query, "count": len(results), "results": results}


@router.get("/projects")
def projects(request: Request = None):
    return [
        {
            "id": p["id"],
            "name": p["name"],
            "status": p["status"],
            "updated_at": p["updated_at"],
        }
        for p in store.listing()
        if not auth.firebase_enabled() or (request is not None and p.get("owner_id") == request.state.user["id"])
    ]


@router.post("/projects", status_code=201, dependencies=[Depends(auth.prompt_budget)])
# Prompt-to-plan coordinator: runs intake, layout recommendations, RAG and planning, then saves requirements for review.
def create(req: Create, request: Request = None):
    started = time.perf_counter()
    timings = {}
    if not req.prompt.strip():
        raise HTTPException(422, "Describe your app first.")
    from modules.engine.reframer import reframe_input

    canonical = reframe_input(req.prompt)
    spec = models.intake(canonical + "\n" + req.reference_text)
    timings["intake_ms"] = round((time.perf_counter() - started) * 1000, 2)
    stage_started = time.perf_counter()
    spec["pages"] = with_home(normalize_pages(spec["pages"], canonical), canonical)
    spec["page_requirements"] = {
        page: CAPABILITIES.get(
            page,
            f"Display the {page.removeprefix('custom_').replace('_', ' ')} screen requested by the customer.",
        )
        for page in spec["pages"]
    }
    recommendations = models.recommend(spec["business"], "home", spec["style"])
    spec["layout_recommendations"] = recommendations
    timings["layout_ms"] = round((time.perf_counter() - stage_started) * 1000, 2)
    stage_started = time.perf_counter()
    rag_comps = retrieve_for_screens(canonical, spec["pages"])
    retrieved_pages = tuple(spec["pages"])
    timings["retrieval_ms"] = round((time.perf_counter() - stage_started) * 1000, 2)
    stage_started = time.perf_counter()
    spec["rag_components"] = rag_comps
    api_plan = None
    if openai_planner.configuration()["configured"]:
        try:
            spec, api_plan = openai_planner.plan_requirements(
                canonical, req.reference_text, spec, rag_components=rag_comps
            )
        except openai_planner.PlannerError as exc:
            # The AI planner is preferred; when it is unavailable the built-in rules still produce a usable plan.
            spec.setdefault("warnings", []).append(f"AI planner unavailable ({exc}); used the built-in rules instead.")
    timings["planning_ms"] = round((time.perf_counter() - stage_started) * 1000, 2)
    # Planning can introduce screens missed by the classifier; retrieve their references too.
    planned_refs = (
        retrieve_for_screens(canonical, spec["pages"])
        if tuple(spec["pages"]) != retrieved_pages else []
    )
    previous_refs = {item["name"]: item for item in rag_comps}
    for item in planned_refs:
        previous = previous_refs.get(item["name"])
        if previous:
            previous["screens"] = list(dict.fromkeys(previous["screens"] + item["screens"]))
        else:
            rag_comps.append(item)
    # Associate only actual selected screens; never claim catalog references are executable imports.
    for item in rag_comps:
        item["screens"] = [
            page
            for page in spec["pages"]
            if page in item.get("screens", [])
            or item["name"]
            in spec.get("screen_configs", {})
            .get(page, {})
            .get("reference_components", [])
        ]
    spec["rag_components"] = rag_comps
    if api_plan:
        api_plan["rag_components"] = rag_comps
    # Products come from what the brief says the customer sells (cakes, cupcakes, cookies...), not a fixed list.
    if not spec.get("products"):
        # Items the brief names for its own screens ("rose", "sunflower", "lily" on a flowers page) are the catalogue;
        # keyword guesses would add unrelated stock (real bouquets for a crochet shop).
        base = [] if has_named_collections(canonical, spec["pages"]) else build_products(req.prompt, spec["business"])
        spec["products"] = collection_products(canonical, spec["pages"], base, spec["business"])
    else:
        # The AI planned the catalogue: keep it, and only fill collection screens it left without products.
        configs = spec.get("screen_configs") or {}
        align_collection_categories(spec["pages"], configs, spec["products"])
        empty = [page for page in spec["pages"] if configs.get(page, {}).get("interaction") == "collection"
                 and configs[page].get("category")
                 and not any(p.get("category") == configs[page]["category"] for p in spec["products"])]
        collection_products(canonical, empty, spec["products"], spec["business"])
        for page in empty:
            configs[page]["category"] = page.removeprefix("custom_").replace("_", " ").title()
    stage_started = time.perf_counter()
    imagery = assign_product_images(spec)
    timings["images_ms"] = round((time.perf_counter() - stage_started) * 1000, 2)
    if api_plan:
        api_plan["products"] = spec["products"]
    pid = uuid.uuid4().hex
    custom_reqs = spec.get("page_requirements", {})
    try:
        complete_custom_screens(canonical, spec["pages"], spec.setdefault("screen_configs", {}), custom_reqs)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    spec["page_requirements"] = custom_reqs
    req_list = generate_requirements(spec)
    design_tokens = req.design.model_dump()
    if "design" not in req.model_fields_set:
        # No colours chosen yet: start from a palette that fits the predicted business and style.
        design_tokens.update(brand_design(spec["business"], spec["style"]))
    design_tokens["layout"] = recommendations[0]["id"]
    if spec.get("design"):
        design_tokens.update({k: v for k, v in spec["design"].items() if v})
    screen_cfgs = spec.get("screen_configs") or {}
    for page in spec["pages"]:
        if page.startswith("custom_"):
            screen_cfgs.setdefault(page, {})["reference_components"] = [
                item["name"] for item in rag_comps if page in item.get("screens", [])
            ][:3]
    excluded = excluded_pages(canonical)
    for page in spec["pages"]:
        screen_cfgs.setdefault(
            page,
            {
                "page": page,
                "title": "",
                "subtitle": "",
                "layout": design_tokens["layout"],
                "show_hero": page == "home",
                "show_search": page in ["home", "products", "search"]
                and "search" not in excluded,
                "show_badges": True,
            },
        )
    for page, screen in screen_cfgs.items():
        if page in ("home", "products") and not screen.get("composition"):
            screen["composition"] = default_composition(spec["business"], page, screen.get("layout", design_tokens["layout"]), canonical)
    default_nfr = generate_non_functional_requirements(spec, design_tokens)
    p = {
        "owner_id": request.state.user["id"] if request is not None and auth.firebase_enabled() else None,
        "id": pid,
        "name": brand_name(req.prompt, req.name),
        "prompt": req.prompt,
        "canonical_prompt": canonical,
        "reference_text": req.reference_text,
        "spec": spec,
        "screen_configs": screen_cfgs,
        "design": design_tokens,
        "requirements": req_list,
        "rag_components": rag_comps,
        "nfr": default_nfr,
        "stack": identify_technology_stack(spec),
        "status": "review",
        "stage": "requirements",
        "events": [],
        "traceability": [],
        "components": [],
        "tests": [],
        "feedback": [],
        "model_warnings": [],
        "models": models.status(),
        "created_at": now(),
        "updated_at": now(),
        "revision": 1,
        "build_revision": None,
        "deployment": None,
        "performance": timings,
        "imagery": imagery,
    }
    p["api_plan"] = api_plan
    if api_plan:
        p["models"]["planner"] = "Jinie Architecture Engine (" + api_plan["model"] + ")"
        p["model_warnings"] += spec["warnings"]
    else:
        p["model_warnings"] += [w for w in spec.get("warnings", []) if w.startswith("AI planner unavailable")]
    if rag_comps:
        p["models"]["rag"] = (
            f"Jinie Component Catalog (Indexed {len(rag_comps)} UI components)"
        )
    p["recommendations"] = models.recommend(spec["business"], "home", spec["style"])
    if not spec.get("design", {}).get("layout"):
        p["design"]["layout"] = p["recommendations"][0]["id"]
    timings["total_ms"] = round((time.perf_counter() - started) * 1000, 2)
    log(
        p,
        "requirements",
        "Screen plan and component references are ready. Review the details and build your application.",
    )
    return p


class RefineDesign(BaseModel):
    instructions: str = Field(min_length=8, max_length=4000)


@router.post("/projects/{pid}/refine-design", dependencies=[Depends(auth.prompt_budget)])
def refine_design(pid: str, req: RefineDesign):
    with store.LOCK:
        p = mutable(pid)
        revision = p["revision"]
    if not openai_planner.configuration()["configured"]:
        raise HTTPException(
            503,
            "Text-based design refinement is unavailable. Use the design controls instead.",
        )
    local_spec = {**p["spec"], "design": p["design"], "screen_configs": p.get("screen_configs", {})}
    prompt = (
        p["prompt"]
        + "\nCurrent appearance: "
        + json.dumps(p["design"])
        + "\nRefine appearance and screen copy only. Keep the existing screens and product catalog. "
        "The following design change takes priority over the earlier appearance: "
        + req.instructions
    )
    try:
        spec, plan = openai_planner.plan_requirements(
            prompt,
            p.get("reference_text", ""),
            local_spec,
            rag_components=p.get("rag_components", []),
        )
    except openai_planner.PlannerError as exc:
        raise HTTPException(502, str(exc)) from exc
    with store.LOCK:
        p = mutable(pid)
        if p["revision"] != revision:
            raise HTTPException(
                409,
                "The project changed during refinement. Retry with the latest version.",
            )
        p["design"].update(spec["design"])
        for page in p["spec"]["pages"]:
            if page in spec.get("screen_configs", {}):
                p.setdefault("screen_configs", {})[page] = spec["screen_configs"][page]
        p["spec"]["screen_configs"] = p["screen_configs"]
        p["spec"]["design"] = p["design"]
        p["api_plan"] = plan
        p["model_warnings"] = spec.get("warnings", [])
        p["revision"] += 1
        p.update(status="review", stage="requirements", tests=[], deployment=None)
        log(
            p,
            "design",
            "Design refinement applied. Rebuild to update the generated app.",
        )
        return p


@router.get("/projects/{pid}")
def get_project(pid: str):
    return fetch(pid)


@router.get("/projects/{pid}/srs.pdf")
@router.get("/projects/{pid}/srs")
def get_srs_pdf(pid: str):
    p = fetch(pid)
    from modules.srs_generator.srs_pdf import generate_srs_pdf

    pdf_bytes = generate_srs_pdf(p)
    safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", p.get("name", "App"))
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="SRS_{safe_name}.pdf"'},
    )


@router.put("/projects/{pid}/review")
# Requirement approval: validates and saves the selected screens and design; building is a separate step.
def review(pid: str, req: Review):
    with store.LOCK:
        p = mutable(pid)
        ids = [r.id for r in req.requirements]
        pages = [r.page for r in req.requirements]
        if len(ids) != len(set(ids)) or len(pages) != len(set(pages)):
            raise HTTPException(422, "Requirement IDs and pages must be unique.")
        if not all(re.fullmatch(r"REQ-\d{3}", i) for i in ids):
            raise HTTPException(422, "Requirement IDs must use REQ-001 format.")
        if "checkout" in pages and "cart" not in pages:
            raise HTTPException(422, "Checkout requires a cart page.")
        reqs = [r.model_dump() for r in req.requirements]
        p.update(
            requirements=reqs,
            design=req.design.model_dump(),
            status="review",
            stage="requirements",
            tests=[],
            deployment=None,
        )
        if req.screen_configs:
            from modules.engine.openai_planner import ScreenConfig

            try:
                p["screen_configs"] = {
                    page: ScreenConfig.model_validate(
                        {
                            **req.screen_configs.get(
                                page, p.get("screen_configs", {}).get(page, {})
                            ),
                            "page": page,
                        }
                    ).model_dump()
                    for page in pages
                }
            except ValueError as exc:
                raise HTTPException(422, "Invalid screen configuration.") from exc
        if p["spec"]["business"] != req.business:
            p["spec"].pop("products", None)
            p["spec"].pop("business_label", None)
        p["spec"]["business"] = req.business
        p["spec"]["pages"] = pages
        p["spec"]["features"] = ["catalog"] + [
            x
            for x in pages
            if x
            in ["cart", "checkout", "search", "contact", "about", "settings", "profile"]
        ]
        p["revision"] += 1
        log(p, "requirements", "Screen customization and review saved.")
        return p


# Build worker: assembles source, bundles the preview and runs structural checks; failures are recorded on the project.
def run_job(pid, cancel, rebuild_only=False):
    try:
        p = fetch(pid)
        build_started = time.perf_counter()
        timing = p.setdefault("performance", {})
        timing["assembly_ms"] = 0
        if not rebuild_only:
            if cancel.is_set():
                raise InterruptedError()
            p["stage"] = "components"
            log(
                p,
                "components",
                "Assembling React Native components and requirement trace links.",
            )
            p = compile_project(p)
            timing["assembly_ms"] = round((time.perf_counter() - build_started) * 1000, 2)
            store.save(p)
        if cancel.is_set():
            raise InterruptedError()
        p["stage"] = "compilation"
        log(
            p,
            "compilation",
            "Bundling actual React Native source for the browser preview.",
        )
        stage_started = time.perf_counter()
        bundle(p)
        timing["bundle_ms"] = round((time.perf_counter() - stage_started) * 1000, 2)
        stage_started = time.perf_counter()
        if cancel.is_set():
            raise InterruptedError()
        p["stage"] = "testing"
        log(
            p, "testing", "Checking approved screens, source files and compiled bundle."
        )
        source = store.folder(pid) / "source"
        config = json.loads((source / "src/config.json").read_text(encoding="utf-8"))
        tester = Tester()
        preview_path = store.folder(pid) / p["_pending_preview"]
        log(p, "testing", "Running behaviour tests: opening each approved screen in a headless browser.")
        behaviour = tester.run_behaviour_tests(preview_path, config, p["requirements"])
        p["tests"] = requirement_results(p["requirements"], config, behaviour)
        p["tests"] += [
            {
                "id": "BUILD-001",
                "requirement": None,
                "name": "React Native Web source bundles successfully",
                "status": "passed",
                "kind": "compilation",
            },
        ]
        p["tests"] += tester.run_tests(source, preview_path, config)
        p["tests"] += behaviour
        p["tests"].append({
            "id": "DEVICE-001",
            "requirement": None,
            "name": "Install on a physical Android/iOS device (use Deploy → Build Android app, or Expo Go)",
            "status": "not_run",
            "kind": "manual",
        })
        counts = {s: sum(t["status"] == s for t in p["tests"]) for s in ("passed", "failed", "not_run")}
        log(p, "testing", f"Tests: {counts['passed']} passed, {counts['failed']} failed, {counts['not_run']} manual/not run.")
        timing["checks_ms"] = round((time.perf_counter() - stage_started) * 1000, 2)
        timing["build_total_ms"] = round((time.perf_counter() - build_started) * 1000, 2)
        store.write(pid, "test-results.json", json.dumps(p["tests"], indent=2))
        store.save(p)
        if any(t["status"] == "failed" for t in p["tests"]):
            raise RuntimeError(
                "Build validation failed: " + "; ".join(t["name"] for t in p["tests"] if t["status"] == "failed")
            )
        p.update(
            status="ready",
            stage="ready",
            build_revision=p["revision"],
            preview_directory=p.pop("_pending_preview"),
            error=None,
            models=models.status(),
        )
        if p.get("api_plan"):
            p["models"]["planner"] = (
                "Jinie Intelligence (" + p["api_plan"]["model"] + ")"
            )
        store.write(pid, "test-results.json", json.dumps(p["tests"], indent=2))
        log(
            p,
            "ready",
            "Build ready. Browser preview uses the generated source; native tests remain separate.",
        )
    except InterruptedError:
        p = fetch(pid)
        p.update(status="cancelled", stage="cancelled")
        log(p, "cancelled", "Build cancelled at a safe checkpoint. You can retry.")
    except Exception as exc:
        BUILD_LOGGER.exception("Build failed", extra={"project_id": pid})
        p = fetch(pid)
        p.update(status="failed", error=str(exc))
        log(p, "error", str(exc))
    finally:
        with store.LOCK:
            if JOBS.get(pid) is cancel:
                JOBS.pop(pid, None)


# Background execution: requires approved requirements and starts a cancellable build thread without blocking the UI.
def launch(pid, rebuild_only=False):
    with store.LOCK:
        p = mutable(pid)
        if not all(r["approved"] for r in p["requirements"]):
            raise HTTPException(
                409, "Accept the requirements and screens before building."
            )
        if rebuild_only and not (store.folder(pid) / "source/App.jsx").exists():
            raise HTTPException(409, "Generate the source first.")
        p.update(
            status="building",
            stage="components" if not rebuild_only else "compilation",
            error=None,
            tests=[],
            deployment=None,
        )
        log(
            p,
            p["stage"],
            "Build started." if not rebuild_only else "Rebuilding edited source.",
        )
        cancel = threading.Event()
        JOBS[pid] = cancel
        threading.Thread(
            target=run_job, args=(pid, cancel, rebuild_only), daemon=True
        ).start()
        return p


@router.post("/projects/{pid}/build")
def build(pid: str):
    return launch(pid)


@router.post("/projects/{pid}/rebuild")
def rebuild(pid: str):
    return launch(pid, True)


@router.post("/projects/{pid}/cancel")
def cancel(pid: str):
    fetch(pid)
    if pid in JOBS:
        JOBS[pid].set()
    return {
        "message": "Cancellation requested; active compiler step will finish before stopping."
    }


@router.get("/projects/{pid}/events")
def events(pid: str, after: int = 0):
    fetch(pid)

    def stream():
        cursor = after
        for _ in range(600):
            p = fetch(pid)
            for e in p["events"]:
                if e["id"] > cursor:
                    yield "data: " + json.dumps(e) + "\n\n"
                    cursor = e["id"]
            if p["status"] not in ["building", "deploying"]:
                break
            time.sleep(0.25)

    return StreamingResponse(stream(), media_type="text/event-stream")


@router.get("/projects/{pid}/files")
def files(pid: str):
    fetch(pid)
    base = store.folder(pid) / "source"
    return sorted(
        str(f.relative_to(base)).replace("\\", "/")
        for f in base.rglob("*")
        if f.is_file()
    )


@router.get("/projects/{pid}/file")
def read_file(pid: str, path: str):
    fetch(pid)
    try:
        f = store.safe_file(pid, path)
    except ValueError:
        raise HTTPException(400, "Invalid path")
    if not f.is_file():
        raise HTTPException(404, "File not found")
    return {"path": path, "content": f.read_text(encoding="utf-8")}


@router.put("/projects/{pid}/file")
def edit_file(pid: str, path: str, req: Edit):
    with store.LOCK:
        p = mutable(pid)
        try:
            f = store.safe_file(pid, path)
        except ValueError:
            raise HTTPException(400, "Invalid path")
        if not f.is_file() or f.suffix not in [".jsx", ".js", ".json", ".md", ".rules"]:
            raise HTTPException(400, "Choose an existing editable source file.")
        if f.suffix == ".json":
            try:
                json.loads(req.content)
            except ValueError:
                raise HTTPException(422, "JSON is invalid.")
        previous = f.read_text(encoding="utf-8")
        store.write(pid, path, req.content)
        affected = [t["requirement"] for t in p.get("traceability", []) if path in t.get("files", [])]
        p.setdefault("edits", []).append(
            {"file": path, "time": now(), "before": previous, "after": req.content, "affected_requirements": affected}
        )
        p.update(status="edited", deployment=None)
        p["revision"] += 1
        log(p, "editor", "Saved " + path + "; rebuild to update preview." + (" Affected requirements: " + ", ".join(affected) if affected else ""))
        return p


class DraftPreview(BaseModel):
    design: Design | None = None
    screen_configs: dict[str, dict] | None = None


_DRAFT_LOCKS: dict[str, threading.Lock] = {}


def draft_id(pid):
    """Separate workspace for the review-time draft so it never touches the approved build or the export."""
    import hashlib
    return hashlib.sha256((pid + ":draft").encode()).hexdigest()[:32]


@router.post("/projects/{pid}/draft-preview")
# Screens tab: compiles the real generated app (same code generator and bundler as a build, no tests) from the
# current, possibly unsaved, design so the screens under review are the app the customer will get.
def draft_preview(pid: str, req: DraftPreview | None = None):
    import copy
    p = fetch(pid)
    lock = _DRAFT_LOCKS.setdefault(pid, threading.Lock())
    with lock:
        started = time.perf_counter()
        d = copy.deepcopy(p)
        d["id"] = draft_id(pid)
        if req and req.design:
            d["design"] = {**d["design"], **req.design.model_dump()}
        if req and req.screen_configs is not None:
            d["screen_configs"] = {**(d.get("screen_configs") or {}), **req.screen_configs}
        for item in d["requirements"]:
            item["approved"] = True
        d["model_warnings"] = []
        d["components"] = []
        try:
            compile_project(d)
            bundle(d)
        except Exception as exc:
            BUILD_LOGGER.warning("Draft preview failed: %s", exc, extra={"project_id": pid})
            raise HTTPException(500, "The draft preview could not be compiled. Build the app to see details.") from None
        directory = d.pop("_pending_preview")
        root = store.folder(d["id"])
        for old in root.glob("preview-*"):
            if old.name != directory:
                shutil.rmtree(old, ignore_errors=True)
    return {"directory": directory, "revision": p["revision"], "ms": round((time.perf_counter() - started) * 1000)}


@router.get("/projects/{pid}/preview/{asset:path}")
def preview(pid: str, asset: str):
    if asset.startswith("~"):
        asset = asset.partition("/")[2]
    p = fetch(pid)
    if asset.startswith("draft/"):
        base = store.folder(draft_id(pid)).resolve()
        asset = asset.removeprefix("draft/")
        if not asset.startswith("preview-"):
            raise HTTPException(404, "Preview asset not found")
    else:
        if p["build_revision"] is None:
            raise HTTPException(409, "Build the project first.")
        base = (store.folder(pid) / p.get("preview_directory", "preview")).resolve()
    path = (base / asset).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        raise HTTPException(404, "Preview asset not found")
    return FileResponse(
        path,
        media_type={
            ".js": "application/javascript",
            ".html": "text/html",
            ".css": "text/css",
            ".webmanifest": "application/manifest+json",
            ".png": "image/png",
        }.get(path.suffix),
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data: https:; manifest-src 'self'; connect-src 'none'; font-src data:;",
        },
    )


@router.get("/projects/{pid}/download")
# Project export: packages a current successful build, generated source and SRS in a customer-name-jinie ZIP.
def download(pid: str):
    p = fetch(pid)
    if p["status"] != "ready" or p["build_revision"] != p["revision"]:
        raise HTTPException(409, "Build the current revision before downloading.")
    # Keep customer names, but remove unsafe filename/path characters.
    customer_name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "-", p["name"])
    customer_name = re.sub(r"\s+", " ", customer_name).strip(" .-")[:100].rstrip(" .") or "App"
    archive_name = f"{customer_name}-jinie"
    ascii_name = archive_name.encode("ascii", "ignore").decode().strip(" .-") or "app-jinie"
    buf = io.BytesIO()
    source_root = store.folder(pid) / "source"
    # Studio-only files stay out of the app; build reports go to docs/ instead of the project root.
    studio_only = {"preview.jsx"}
    reports = {"traceability.json", "test-results.json"}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in source_root.rglob("*"):
            if not f.is_file():
                continue
            rel = f.relative_to(source_root).as_posix()
            if rel in studio_only:
                continue
            if rel in reports or rel.startswith("model-candidates/"):
                rel = "docs/" + rel
            z.write(f, archive_name + "/" + rel)
        preview_dir = store.folder(pid) / p.get("preview_directory", "preview")
        if preview_dir.exists():
            for f in preview_dir.rglob("*"):
                if f.is_file():
                    z.write(f, archive_name + "/web-build/" + f.relative_to(preview_dir).as_posix())
        z.writestr(archive_name + "/docs/SRS.md", srs_markdown(p))
        z.writestr(archive_name + "/docs/TEST-REPORT.md", test_report_markdown(p))
    return Response(
        buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{ascii_name}.zip"; filename*=UTF-8\'\'{quote(archive_name + ".zip", safe="")}'},
    )


@router.get("/projects/{pid}/srs.json")
def srs_data(pid: str):
    return build_srs(fetch(pid))


@router.get("/projects/{pid}/srs.md")
def srs(pid: str):
    return Response(
        srs_markdown(fetch(pid)),
        media_type="text/markdown",
        headers={"Content-Disposition": 'attachment; filename="SRS.md"'},
    )


@router.post("/projects/{pid}/feedback")
def feedback(pid: str, req: Feedback):
    with store.LOCK:
        p = mutable(pid)
        if req.requirement_id not in [r["id"] for r in p["requirements"]]:
            raise HTTPException(422, "Choose a requirement ID from this project.")
        p["feedback"].append(
            dict(id="FB-" + uuid.uuid4().hex[:8], time=now(), **req.model_dump())
        )
        for r in p["requirements"]:
            if r["id"] == req.requirement_id:
                r["approved"] = False
        p.update(status="review", deployment=None)
        p["revision"] += 1
        log(
            p,
            "feedback",
            "Feedback linked to "
            + req.requirement_id
            + ". Review that requirement and rebuild.",
        )
        return p


@router.post("/references")
async def references(file: UploadFile = File(...)):
    data = await file.read(2_000_001)
    if len(data) > 2_000_000:
        raise HTTPException(413, "Reference limit is 2 MB.")
    suffix = (file.filename or "").rsplit(".", 1)[-1].lower()
    if suffix == "pdf":
        from pypdf import PdfReader

        try:
            text = "\n".join(
                p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages[:30]
            )
        except Exception:
            raise HTTPException(
                422,
                "Could not read this PDF. Upload a text-based PDF or paste its text.",
            )
    elif suffix in ["txt", "md", "json"]:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(422, "Use UTF-8 text.")
    elif suffix in ["png", "jpg", "jpeg", "webp"]:
        cli = shutil.which("tesseract")
        if not cli:
            raise HTTPException(
                409,
                "Image text extraction needs Tesseract installed on the backend. Install it or paste a description. This is OCR, not visual layout recognition.",
            )
        with tempfile.TemporaryDirectory() as tmp:
            path = __import__("pathlib").Path(tmp) / ("reference." + suffix)
            path.write_bytes(data)
            result = subprocess.run(
                [cli, str(path), "stdout", "-l", "eng"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode:
                raise HTTPException(
                    422,
                    "Could not extract text from the image. Paste a written description instead.",
                )
            text = result.stdout
        if not text.strip():
            raise HTTPException(
                422, "No readable text found. Describe the layout in your prompt."
            )
    else:
        raise HTTPException(
            415, "Supported references: PDF, TXT, Markdown, JSON, PNG, JPEG and WebP."
        )
    return {"name": file.filename, "text": text[:24000], "truncated": len(text) > 24000}


@router.get("/deploy/web-status")
# Whether this backend can publish web apps (Firebase CLI reachable and signed in), with setup guidance if not.
def deploy_web_status():
    return web_status()


@router.get("/projects/{pid}/phone-link")
# Instant phone QR: a same-Wi-Fi link to the current build, with no account or publishing step.
def phone_link_for(pid: str):
    from modules.deployment_manager import phone_link

    p = fetch(pid)
    if p["build_revision"] is None:
        raise HTTPException(409, "Build the project first.")
    found = phone_link.link(pid)
    if not found:
        raise HTTPException(503, "Phone link unavailable: connect this computer to Wi-Fi (or set JINIE_PHONE_LINK=1).")
    return found


@router.post("/projects/{pid}/deploy")
# Web app deployment: publishes the current build to its own Firebase Hosting site and returns a link + QR code.
def deploy(pid: str):
    with store.LOCK:
        p = mutable(pid)
        status = web_status()
        if not status["ready"]:
            raise HTTPException(409, status["setup"])
        project = status["project"]
        if p["status"] != "ready" or p["build_revision"] != p["revision"]:
            raise HTTPException(409, "Build the current revision before deployment.")
        p.update(status="deploying", error=None)
        log(p, "deployment", "Publishing the web app to Firebase Hosting (first time: about 1-2 minutes).")

    def work():
        deploy_project(p, pid, project)

    threading.Thread(target=work, daemon=True).start()
    return p


# ---- One-click native builds and app store submission (Expo Application Services) ----
from fastapi import Form

from modules.deployment_manager import store_deploy


def _store_owner(request: Request):
    user = getattr(request.state, "user", None)
    if user and (user.get("is_guest") or str(user.get("id", "")).startswith("guest:")):
        raise HTTPException(403, "Sign in with an account to build and publish apps.")
    return (user or {}).get("id")


class StoreDeploy(BaseModel):
    target: Literal["apk", "play_store", "app_store"]


class ExpoToken(BaseModel):
    token: str = Field(min_length=20, max_length=200)


@router.get("/store/status")
def store_status(request: Request, refresh: bool = False):
    return store_deploy.account_status(_store_owner(request), refresh)


@router.post("/store/expo-token")
def store_expo_token(req: ExpoToken, request: Request):
    try:
        return store_deploy.save_expo_token(_store_owner(request), req.token)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/store/google-key")
async def store_google_key(request: Request, file: UploadFile = File(...)):
    data = await file.read(64_001)
    if len(data) > 64_000:
        raise HTTPException(413, "Service-account keys are small JSON files.")
    try:
        email = store_deploy.save_google_key(_store_owner(request), data)
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(422, str(exc) if isinstance(exc, ValueError) else "Upload the JSON key file.") from exc
    return {"saved": True, "service_account": email}


@router.post("/store/apple-key")
async def store_apple_key(request: Request, file: UploadFile = File(...), key_id: str = Form(...),
                          issuer_id: str = Form(...), team_id: str = Form(...),
                          team_type: str = Form("INDIVIDUAL")):
    data = await file.read(16_001)
    try:
        store_deploy.save_apple_key(_store_owner(request), data, key_id.strip(), issuer_id.strip(),
                                    team_id.strip(), team_type)
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(422, str(exc) if isinstance(exc, ValueError) else "Upload the .p8 key file.") from exc
    return {"saved": True}


@router.post("/projects/{pid}/store-deploy")
# One-click store deployment: builds the current export on EAS (APK, Play Store or App Store) in the background.
def store_deploy_project(pid: str, req: StoreDeploy, request: Request):
    owner = _store_owner(request)
    with store.LOCK:
        p = mutable(pid)
        if p["status"] != "ready" or p["build_revision"] != p["revision"]:
            raise HTTPException(409, "Build the current revision before publishing.")
        if (p.get("store") or {}).get("status") in {"PREPARING", "IN_QUEUE", "NEW", "IN_PROGRESS", "PENDING_CANCEL"}:
            raise HTTPException(409, "A store build for this app is already running.")
        if p.get("owner_id") != owner and owner is not None:
            raise HTTPException(404, "Project not found")
        try:
            return store_deploy.start(p, req.target)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc


@router.post("/projects/{pid}/store-deploy/refresh")
# "Check again": fetches the latest EAS state for a queued, timed-out or interrupted store build.
def store_deploy_refresh(pid: str, request: Request):
    owner = _store_owner(request)
    p = fetch(pid)
    if p.get("owner_id") != owner and owner is not None:
        raise HTTPException(404, "Project not found")
    try:
        return store_deploy.refresh(p)
    except Exception as exc:
        raise HTTPException(502, "Could not reach Expo: " + str(exc)[-300:]) from None


# ---- SRS editor: purpose, users, constraints, assumptions, priorities, acceptance criteria and NFRs ----
class NfrItem(BaseModel):
    id: str = Field(pattern=r"^NFR-\d{3}$")
    category: str = Field(min_length=2, max_length=60)
    text: str = Field(min_length=5, max_length=2000)


class RequirementDetail(BaseModel):
    id: str
    priority: Literal["Must", "Should", "Could"] = "Must"
    acceptance: list[str] = Field(default_factory=list, max_length=12)


class SrsEdit(BaseModel):
    purpose: str | None = Field(None, max_length=4000)
    users: list[str] | None = Field(None, max_length=12)
    constraints: list[str] | None = Field(None, max_length=20)
    assumptions: list[str] | None = Field(None, max_length=20)
    requirements: list[RequirementDetail] = Field(default_factory=list, max_length=12)
    nfr: list[NfrItem] | None = Field(None, max_length=30)


@router.put("/projects/{pid}/srs")
# SRS editing: stores user-authored SRS content (it overrides generated defaults) and records a revision history entry.
def edit_srs(pid: str, req: SrsEdit):
    with store.LOCK:
        p = mutable(pid)
        meta = p.setdefault("srs_meta", {})
        changes = []
        for key in ("purpose", "users", "constraints", "assumptions"):
            value = getattr(req, key)
            if value is None:
                continue
            value = value.strip() if isinstance(value, str) else [v.strip() for v in value if v.strip()]
            if value != meta.get(key):
                meta[key] = value
                changes.append(key)
        known = {r["id"]: r for r in p["requirements"]}
        for detail in req.requirements:
            target = known.get(detail.id)
            if target is None:
                raise HTTPException(422, f"Unknown requirement {detail.id}.")
            acceptance = [a.strip() for a in detail.acceptance if a.strip()]
            if target.get("priority", "Must") != detail.priority or target.get("acceptance", []) != acceptance:
                target.update(priority=detail.priority, acceptance=acceptance)
                changes.append(detail.id)
        if req.nfr is not None:
            nfr = [n.model_dump() for n in req.nfr]
            if len({n["id"] for n in nfr}) != len(nfr):
                raise HTTPException(422, "NFR IDs must be unique.")
            if nfr != p.get("nfr"):
                p["nfr"] = nfr
                changes.append("non-functional requirements")
        if changes:
            p.setdefault("srs_history", []).append(
                {"time": now(), "revision": p["revision"], "change": "Edited " + ", ".join(changes)})
            log(p, "srs", "SRS updated: " + ", ".join(changes) + ".")
        return p


@router.get("/projects/{pid}/logs")
# Project log export: every timestamped event of this project (stage, level, message) as a text file.
def project_logs(pid: str):
    p = fetch(pid)
    lines = [f"{e['time']}  {e.get('level', 'info').upper():<7}  {e['stage']:<12}  {e['message']}" for e in p["events"]]
    header = f"Jinie activity log - {p['name']} ({pid})\nRevision {p['revision']}, status {p['status']}\n\n"
    return Response(header + "\n".join(lines) + "\n", media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="jinie-log-{pid[:8]}.txt"'})
