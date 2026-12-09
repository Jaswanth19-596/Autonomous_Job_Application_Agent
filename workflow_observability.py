"""Terminal progress, logging context, and business-status persistence."""
from collections.abc import Mapping
from contextlib import contextmanager
from inspect import iscoroutinefunction
from functools import wraps
import logging
from time import perf_counter
from langgraph.errors import GraphBubbleUp
from utilities.terminal_progress import (
    activity_status,
    log_workflow_event,
    show_activity_failed,
    show_activity_finished,
    show_activity_started,
    trace_node_progress,
)
from langgraph.config import get_config
from structlog.contextvars import bound_contextvars

logger = logging.getLogger(__name__)


def trace_node(function):
    """Add terminal progress and file logging to a graph node."""
    return log_node_execution(trace_node_progress(function))


def log_node_execution(function):
    """Log each node invocation while retaining its LangGraph signature."""
    node_name = function.__name__

    @contextmanager
    def execution(state):
        try:
            configurable = get_config().get("configurable", {})
        except RuntimeError:
            configurable = {}
        job_id = state.get("job_id") if isinstance(state, Mapping) else None
        if job_id is None:
            job_id = configurable.get("job_id")

        with bound_contextvars(
            node=node_name, thread_id=configurable.get("thread_id"), job_id=job_id,
        ):
            started = perf_counter()
            logger.info("node.started")
            try:
                yield
            except GraphBubbleUp:
                logger.info("node.paused", extra={
                    "duration_ms": round((perf_counter() - started) * 1000, 2),
                })
                raise
            except Exception as exc:
                logger.exception("node.failed", extra={
                    "duration_ms": round((perf_counter() - started) * 1000, 2),
                    "error_type": type(exc).__name__,
                })
                raise
            else:
                logger.info("node.completed", extra={
                    "duration_ms": round((perf_counter() - started) * 1000, 2),
                })

    if iscoroutinefunction(function):
        @wraps(function)
        async def async_wrapper(state, *args, **kwargs):
            with execution(state):
                try:
                    return await function(state, *args, **kwargs)
                except GraphBubbleUp:
                    raise  # Waiting for human input is not a node failure.
                except Exception as exc:
                    runtime = kwargs.get("runtime") or (args[0] if args else None)
                    if runtime is not None and isinstance(state, Mapping) and state.get("job_id") is not None:
                        try:
                            await append_run_event(state, runtime, function.__name__,
                                f"Step failed: {type(exc).__name__}. This attempt failed; a retry may follow. Check application logs for details.")
                        except Exception:
                            logger.exception("Could not save node failure event")
                    raise
        return async_wrapper

    @wraps(function)
    def wrapper(state, *args, **kwargs):
        with execution(state):
            return function(state, *args, **kwargs)
    return wrapper


async def await_with_progress(node_name, activity, awaitable, *, show_progress=True):
    """Coordinate execution and terminal presentation."""
    if show_progress:
        show_activity_started(node_name, activity)
    try:
        with activity_status(node_name, activity, enabled=show_progress):
            result = await awaitable
    except Exception as exc:
        show_activity_failed(node_name, activity, exc)
        raise
    if show_progress:
        show_activity_finished(node_name, activity)
    return result


def finish_application_tracking(state, outcome, *, workbook_path=None, workbook_updates=None):
    """Persist business status and report the application outcome."""
    if workbook_path is not None and workbook_updates:
        from pathlib import Path
        from workbook.jobs_workbook import update_job_row
        update_job_row(Path(workbook_path), str(state["job_details"]["id"]), workbook_updates)
    log_workflow_event("Application finished", outcome=outcome)
    return {}


async def append_run_event(state, runtime, node_name, event):
    """Append a UI/model-friendly stage update without changing workflow messages."""
    details = state.get("job_details") or {}
    if hasattr(details, "model_dump"):
        details = details.model_dump()
    await runtime.context.database_repo.add_event(
        job_id=state["job_id"],
        node_name=node_name,
        event=event,
        job_title=details.get("title") or "not extracted",
        company_name=details.get("companyName") or details.get("company_name") or "not extracted",
    )
