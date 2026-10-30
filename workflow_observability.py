"""Terminal progress, logging context, and business-status persistence."""
from inspect import iscoroutinefunction
from functools import wraps
import logging
from langgraph.errors import GraphBubbleUp
from utilities.terminal_progress import (
    activity_status,
    log_workflow_event,
    show_activity_failed,
    show_activity_finished,
    show_activity_started,
    trace_node_progress,
)
from utilities.timing import Stopwatch
from langgraph.config import get_config
from structlog.contextvars import bound_contextvars



def trace_node(function):
    """Add terminal lifecycle output and logging context to a graph node."""
    if function.__name__ == "tool_node":
        return function

    return bind_data_to_logs(trace_node_progress(function))


def bind_data_to_logs(function):
    def context():
        try:
            thread_id = get_config().get("configurable", {}).get("thread_id")
        except RuntimeError:
            thread_id = None
        return bound_contextvars(thread_id=thread_id, node=function.__name__)

    if iscoroutinefunction(function):
        @wraps(function)
        async def async_wrapper(state, *args, **kwargs):
            with context():
                try:
                    return await function(state, *args, **kwargs)
                except GraphBubbleUp:
                    raise  # Waiting for human input is not a node failure.
                except Exception as exc:
                    runtime = kwargs.get("runtime") or (args[0] if args else None)
                    if runtime is not None and state.get("job_id") is not None:
                        try:
                            await append_run_event(state, runtime, function.__name__,
                                f"Step failed: {type(exc).__name__}. This attempt failed; a retry may follow. Check application logs for details.")
                        except Exception:
                            logging.getLogger(__name__).exception("Could not save node failure event")
                    raise
        return async_wrapper

    @wraps(function)
    def wrapper(state, *args, **kwargs):
        with context():
            return function(state, *args, **kwargs)
    return wrapper


async def await_with_progress(node_name, activity, awaitable, *, show_progress=True):
    """Coordinate execution, elapsed-time measurement, and terminal presentation."""
    timer = Stopwatch()
    if show_progress:
        show_activity_started(node_name, activity)
    try:
        with activity_status(node_name, activity, enabled=show_progress):
            result = await awaitable
    except Exception as exc:
        show_activity_failed(node_name, activity, timer.elapsed_seconds, exc)
        raise
    if show_progress:
        show_activity_finished(node_name, activity, timer.elapsed_seconds)
    return result


def finish_application_tracking(state, outcome, *, workbook_path=None, workbook_updates=None):
    """Persist business status only; trace metrics are imported separately."""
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
    await runtime.context.repo.add_event(
        job_id=state["job_id"],
        node_name=node_name,
        event=event,
        job_title=details.get("title") or "not extracted",
        company_name=details.get("companyName") or details.get("company_name") or "not extracted",
    )
