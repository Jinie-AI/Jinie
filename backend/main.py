"""Run from backend/: python -m uvicorn main:app --reload --host 127.0.0.1"""

import os
import threading
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env", override=False)
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from modules.logger.setup import REQUEST_ID, REQUEST_PATH, configure_logging, get_logger

configure_logging()
from modules.engine import models
from modules.utilities import store
from modules.engine.api import router

LOGGER = get_logger("http")
QUIET = ("/preview/", "/events", "/health")  # high-frequency endpoints are logged at DEBUG

app = FastAPI(title="Jinie Studio", version="2.0.0")


@app.middleware("http")
# Request logging: one line per API call with a request id, status and duration; the id is returned to the client.
async def request_logging(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
    request_id = "".join(ch for ch in request_id if ch.isalnum() or ch in "-_")[:64] or uuid.uuid4().hex
    REQUEST_ID.set(request_id)
    REQUEST_PATH.set(request.url.path)
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        LOGGER.exception("Unhandled error in %s %s", request.method, request.url.path,
                         extra={"method": request.method, "duration_ms": round((time.perf_counter() - started) * 1000, 1)})
        response = JSONResponse({"detail": "Internal server error. Quote this reference when reporting it.",
                                 "request_id": request_id}, status_code=500)
    duration = round((time.perf_counter() - started) * 1000, 1)
    level = 20 if not any(q in request.url.path for q in QUIET) else 10
    if response.status_code >= 500:
        level = 40
    elif response.status_code >= 400:
        level = 30
    LOGGER.log(level, "%s %s -> %s (%.1f ms)", request.method, request.url.path, response.status_code, duration,
               extra={"method": request.method, "status": response.status_code, "duration_ms": duration})
    response.headers["X-Request-ID"] = request_id
    return response
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv(
        "JINIE_ALLOWED_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174",
    ).split(","),
    allow_origin_regex=r"https?://.*",
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)
app.include_router(router)


@app.on_event("startup")
def recover_interrupted_jobs():
    LOGGER.info("Jinie backend starting; models: %s", models.status())
    for p in store.listing():
        if p["status"] in ["building", "deploying"]:
            LOGGER.warning("Marking interrupted job as failed", extra={"project_id": p["id"]})
            p.update(
                status="failed",
                error="Server restarted during this job. Retry the build or deployment.",
            )
            store.save(p)
    if os.getenv("JINIE_WARM_MODELS", "1") == "1":
        threading.Thread(target=models.warmup, name="jinie-model-warmup", daemon=True).start()
    from modules.deployment_manager import phone_link

    phone_link.start()  # read-only server for the same-Wi-Fi phone QR of each built app


@app.get("/")
def root():
    return {"status": "ok", "docs": "/docs"}


@app.on_event("shutdown")
def close_database():
    store.close()
