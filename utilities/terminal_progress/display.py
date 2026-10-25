"""Terminal rendering only: lifecycle messages, workflow events, and tool panels."""

import json
import os
import re
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime
from functools import wraps
from inspect import iscoroutinefunction
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.text import Text

_MAX_TOOL_OUTPUT_CHARS = 2_000
_MAX_VALUE_CHARS = 240
_VERBOSE_TOOL_LOGS = os.getenv("JOB_AGENT_VERBOSE_TOOL_LOGS", "0").lower() in {"1", "true", "yes"}
console = Console(highlight=False)


def print_message(message: object = "") -> None:
    """Write ordinary CLI output without adding Rich markup or timestamps."""
    print(message)


def _print_progress(message: str) -> None:
    """Print immediately, including when stdout is redirected or buffered."""
    timestamp = datetime.now().strftime("%H:%M:%S")
    console.print(Text(f"[{timestamp}] {message}", style="dim"))


def log_node_stage(node_name: str, stage: str) -> None:
    """Print intra-node stage progress with timestamp."""
    _print_progress(f"[{node_name}] {stage}")


def log_workflow_event(event: str, **details: Any) -> None:
    """Print a compact, redacted workflow decision or state transition."""
    detail_text = ""
    if details:
        safe_details = _shorten_values(_redact_sensitive_values(details))
        detail_text = " " + json.dumps(safe_details, ensure_ascii=False, default=str)
    _print_progress(f"↳ {event}{detail_text}")


def _format_state_summary(state: Any) -> str:
    """Generate a compact one-line string summarizing the workflow state for terminal progress."""
    if not isinstance(state, Mapping):
        return ""
    parts: list[str] = []
    if state.get("user_node_decision"):
        parts.append(f"decision={state['user_node_decision']}")
    if state.get("current_job"):
        job = state["current_job"]
        if isinstance(job, dict):
            job_title = job.get("job_title") or job.get("title") or job.get("job_url") or "active_job"
        else:
            job_title = str(job)
        parts.append(f"job='{_shorten_values(job_title)}'")
    elif state.get("job_url"):
        parts.append(f"url='{_shorten_values(state['job_url'])}'")
    if state.get("application_queue"):
        parts.append(f"queue_len={len(state['application_queue'])}")
    if state.get("validation_phase") and state.get("validation_phase") != "ELIGIBLE":
        parts.append(f"val_phase={state['validation_phase']}")
    if state.get("resolution_phase") and state.get("resolution_phase") != "FAILED":
        parts.append(f"res_phase={state['resolution_phase']}")
    if state.get("login_phase") and state.get("login_phase") != "FAILED":
        parts.append(f"login_phase={state['login_phase']}")
    if state.get("job_application_phase") and state.get("job_application_phase") != "NOT_APPLIED":
        parts.append(f"app_phase={state['job_application_phase']}")
    if state.get("verification_phase") and state.get("verification_phase") != "NOT_APPLIED":
        parts.append(f"verif_phase={state['verification_phase']}")
    if state.get("requires_human"):
        parts.append("requires_human=True")
    return f" ({', '.join(parts)})" if parts else ""


def _redact_sensitive_values(value: Any) -> Any:
    sensitive_keys = {"password", "token", "secret", "authorization", "api_key"}

    if isinstance(value, dict):
        return {
            key: (
                "***REDACTED***"
                if key.lower() in sensitive_keys
                else _redact_sensitive_values(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_sensitive_values(item) for item in value]
    return value


def _shorten_values(value: Any) -> Any:
    """Keep the terminal log readable when a tool receives a long URL or script."""
    if isinstance(value, str) and len(value) > _MAX_VALUE_CHARS:
        return f"{value[:_MAX_VALUE_CHARS - 3]}..."
    if isinstance(value, dict):
        return {key: _shorten_values(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_shorten_values(item) for item in value]
    return value


def _extract_text_output(tool_result: Any) -> str:
    """Unwrap MCP text blocks instead of printing their Python representation."""
    if isinstance(tool_result, dict):
        if isinstance(tool_result.get("text"), str):
            return tool_result["text"]
        return json.dumps(tool_result, indent=2, ensure_ascii=False, default=str)

    if isinstance(tool_result, (list, tuple)):
        parts = [_extract_text_output(item) for item in tool_result]
        return "\n".join(part for part in parts if part)

    content = getattr(tool_result, "content", None)
    if content is not None:
        return _extract_text_output(content)

    return str(tool_result)


def log_tool_calls(node_name: str, tool_calls: list[dict[str, Any]]) -> None:
    """Show requested tools only when verbose tool logging is enabled."""
    if not _VERBOSE_TOOL_LOGS or not tool_calls:
        return
    for index, tool_call in enumerate(tool_calls, start=1):
        arguments = json.dumps(
            _shorten_values(_redact_sensitive_values(tool_call.get("args", {}))),
            indent=2,
            default=str,
            ensure_ascii=False,
        )
        timestamp = datetime.now().strftime("%H:%M:%S")
        console.print()
        console.print(
            Panel(
                Syntax(arguments, "json", theme="monokai", word_wrap=True),
                title=(
                    f"[dim][{timestamp}][/dim] "
                    f"[bold cyan]{node_name}[/bold cyan] "
                    f"[bold white]› {tool_call.get('name', 'tool')}[/bold white]"
                ),
                subtitle="[dim]tool call[/dim]",
                border_style="cyan",
                padding=(0, 1),
                expand=False,
            )
        )


def _redact_sensitive_text(value: str) -> str:
    """Redact common credential fields when an external tool returns plain text."""
    return re.sub(
        r'(?i)(password|token|secret|authorization|api_key)(\s*[=:]\s*["\']?)([^\s,"\']+)',
        r'\1\2***REDACTED***',
        value,
    )


def log_tool_result(node_name: str, tool_name: str, tool_result: Any) -> None:
    """Show a completed tool result only when verbose tool logging is enabled."""
    if not _VERBOSE_TOOL_LOGS:
        return
    output = _redact_sensitive_text(_extract_text_output(tool_result)).strip()
    if len(output) > _MAX_TOOL_OUTPUT_CHARS:
        output = f"{output[:_MAX_TOOL_OUTPUT_CHARS]}... [output truncated]"
    if not output:
        output = "(no text output)"
    timestamp = datetime.now().strftime("%H:%M:%S")
    console.print(
        Panel(
            Text(output),
            title=(
                f"[dim][{timestamp}][/dim] "
                f"[bold green]{node_name}[/bold green] "
                f"[bold white]✓ {tool_name}[/bold white]"
            ),
            subtitle="[dim]tool result[/dim]",
            border_style="green",
            padding=(0, 1),
            expand=False,
        )
    )



def trace_node_progress(function):
    """Display node lifecycle messages without measuring or changing node results."""
    node_name = function.__name__
    if iscoroutinefunction(function):
        @wraps(function)
        async def async_wrapper(state, *args, **kwargs):
            _print_progress(f"→ {node_name}{_format_state_summary(state)}")
            try:
                result = await function(state, *args, **kwargs)
            except Exception as exc:
                _print_progress(f"{node_name} — failed: {type(exc).__name__}: {exc}")
                raise
            _print_progress(f"← {node_name}")
            return result
        return async_wrapper

    @wraps(function)
    def sync_wrapper(state, *args, **kwargs):
        _print_progress(f"→ {node_name}{_format_state_summary(state)}")
        try:
            result = function(state, *args, **kwargs)
        except Exception as exc:
            _print_progress(f"{node_name} — failed: {type(exc).__name__}: {exc}")
            raise
        _print_progress(f"← {node_name}")
        return result
    return sync_wrapper


@contextmanager
def activity_status(node_name: str, activity: str, *, enabled: bool = True):
    """Show a spinner while the caller owns execution and timing."""
    if enabled:
        with console.status(
            f"[bold yellow]◌ {node_name}[/bold yellow] [dim]— {activity}[/dim]",
            spinner="dots",
            spinner_style="yellow",
        ):
            yield
    else:
        yield


def show_activity_started(node_name: str, activity: str) -> None:
    _print_progress(f"[{node_name}] Starting: {activity}")


def show_activity_finished(node_name: str, activity: str, elapsed_seconds: float) -> None:
    _print_progress(f"[{node_name}] Finished: {activity} ({elapsed_seconds:.1f}s)")


def show_activity_failed(node_name: str, activity: str, elapsed_seconds: float, error: Exception) -> None:
    _print_progress(f"[{node_name}] Failed: {activity} ({elapsed_seconds:.1f}s) — {type(error).__name__}: {error}")
