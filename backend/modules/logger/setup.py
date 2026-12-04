"""Module 08: application logging.

* JSON-lines log file (runtime/logs/jinie.log, rotated at 5 MB, 5 files kept) for every module
* readable console output for developers
* request context (request id, method, path) attached to every record logged while handling a request
* secrets (API keys, tokens, passwords, private keys) are masked before anything is written

Level: JINIE_LOG_LEVEL (default INFO). Directory: JINIE_LOG_DIR (default <data dir>/logs).
"""
import contextvars
import json
import logging
import os
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

REQUEST_ID = contextvars.ContextVar("jinie_request_id", default=None)
REQUEST_PATH = contextvars.ContextVar("jinie_request_path", default=None)
_SECRET = re.compile(
    r"(sk-[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
    r"|(?i:Bearer\s+)[A-Za-z0-9._~+/=-]{10,}"
    r"|(?i:(?:token|password|passwd|secret|api[_-]?key|authorization)[\"']?\s*[:=]\s*[\"']?(?:Bearer\s+)?)[^\s\"',;]{6,})")
_configured = False


def redact(text):
    return _SECRET.sub(lambda m: m.group(0)[:4] + "***[redacted]", str(text))


class ContextFilter(logging.Filter):
    def filter(self, record):
        record.request_id = REQUEST_ID.get()
        record.path = REQUEST_PATH.get()
        return True


class JsonFormatter(logging.Formatter):
    FIELDS = ("project_id", "stage", "status", "duration_ms", "method", "user")

    def format(self, record):
        data = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S") + f".{int(record.msecs):03d}",
            "level": record.levelname,
            "logger": record.name,
            "message": redact(record.getMessage()),
        }
        for key in ("request_id", "path", *self.FIELDS):
            value = getattr(record, key, None)
            if value is not None:
                data[key] = value
        if record.exc_info:
            data["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(data, ensure_ascii=False)


class ConsoleFormatter(logging.Formatter):
    def format(self, record):
        prefix = f"[{record.request_id[:8]}] " if getattr(record, "request_id", None) else ""
        project = f"(project {record.project_id[:8]}) " if getattr(record, "project_id", None) else ""
        line = f"{self.formatTime(record, '%H:%M:%S')} {record.levelname:<7} {record.name}: {prefix}{project}{redact(record.getMessage())}"
        if record.exc_info:
            line += "\n" + redact(self.formatException(record.exc_info))
        return line


def log_dir():
    from modules.utilities import store

    path = Path(os.getenv("JINIE_LOG_DIR") or (store.DATA / "logs"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def configure_logging():
    """Idempotent; called once at app start."""
    global _configured
    if _configured:
        return logging.getLogger("jinie")
    level = getattr(logging, os.getenv("JINIE_LOG_LEVEL", "INFO").upper(), logging.INFO)
    root = logging.getLogger("jinie")
    root.setLevel(level)
    root.propagate = False
    context = ContextFilter()
    file_handler = RotatingFileHandler(log_dir() / "jinie.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    file_handler.setFormatter(JsonFormatter())
    file_handler.addFilter(context)
    console = logging.StreamHandler()
    console.setFormatter(ConsoleFormatter())
    console.addFilter(context)
    root.handlers[:] = [file_handler, console]
    # Route the project's existing module loggers (modules.*) into the same handlers.
    modules = logging.getLogger("modules")
    modules.setLevel(level)
    modules.propagate = False
    modules.handlers[:] = [file_handler, console]
    _configured = True
    return root


def get_logger(name):
    return logging.getLogger("jinie." + name)
