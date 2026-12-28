"""Application file logging configuration; importing this module has no side effects."""

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

import structlog

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOGS_DIR = Path(os.getenv("JOB_AGENT_LOG_DIR", PROJECT_ROOT / "logs"))
APP_LOG_FILE_PATH = LOGS_DIR / "app.log"

_HANDLER_NAME = "job_agent_app_file"

OWN_LOGGERS = (
    "application_nodes", "user_nodes", "job_nodes", "nodes",
    "utilities", "workbook", "jobs", "models", "prompts", "mcp_connection",
    "app", "workflow_observability", "__main__",
    "workflow_nodes", "workflow", "agent", "consumer",
)

NOISY_LOGGERS = (
    "urllib3", "requests", "google", "googleapiclient", "google_auth_oauthlib",
    "google.auth", "websockets", "httpcore", "httpx", "openai", "asyncio", "aiosqlite",
)


class AppLogFilter(logging.Filter):
    """Keep our own records at any level, and everyone's WARNING and above."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno >= logging.WARNING:
            return True
        return any(
            record.name == mod or record.name.startswith(f"{mod}.")
            for mod in OWN_LOGGERS
        )


def setup_application_logging() -> None:
    """Idempotent: safe to call more than once, and never replaces other handlers."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    level = getattr(logging, os.getenv("JOB_AGENT_LOG_LEVEL", "INFO").upper(), logging.DEBUG)

    shared = [
        structlog.contextvars.merge_contextvars,   # node, job_id, run_id bound elsewhere
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]

    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    root = logging.getLogger()
    root.setLevel(level)

    if not any(h.get_name() == _HANDLER_NAME for h in root.handlers):
        handler = RotatingFileHandler(
            APP_LOG_FILE_PATH,
            maxBytes=int(os.getenv("JOB_AGENT_LOG_MAX_BYTES", "10000000")),
            backupCount=int(os.getenv("JOB_AGENT_LOG_BACKUP_COUNT", "3")),
            encoding="utf-8",
        )
        handler.set_name(_HANDLER_NAME)
        handler.setLevel(level)
        handler.addFilter(AppLogFilter())
        handler.setFormatter(
            structlog.stdlib.ProcessorFormatter(
                # your existing logger.info(..., extra={...}) calls flow through here
                foreign_pre_chain=[*shared, structlog.stdlib.ExtraAdder()],
                processors=[
                    structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                    structlog.processors.format_exc_info,
                    structlog.processors.JSONRenderer(),
                ],
            )
        )
        root.addHandler(handler)

    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
