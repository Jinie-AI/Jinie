"""Module 08: timestamped generation events, persisted on the project and written to the application log."""
import logging
from datetime import datetime, timezone

from modules.logger.setup import get_logger, redact
from modules.utilities import store

LOGGER = get_logger("events")
LEVELS = {"error": "error", "cancelled": "warning"}


def now():
    return datetime.now(timezone.utc).isoformat()


def log(p, stage, message, level=None):
    """Record a project event (shown live in the Studio) and log it with its level and project id."""
    level = level or LEVELS.get(stage, "info")
    message = redact(message)
    p["events"].append(
        {"id": len(p["events"]) + 1, "time": now(), "stage": stage, "level": level, "message": message}
    )
    p["updated_at"] = now()
    LOGGER.log(getattr(logging, level.upper(), logging.INFO), message,
               extra={"project_id": p.get("id"), "stage": stage})
    store.save(p)
