"""Best-effort desktop notifications without additional dependencies."""

import logging
import subprocess
import sys

logger = logging.getLogger(__name__)

_SCRIPT = '''on run argv
    display notification (item 1 of argv) with title "Job Application Agent needs your help" sound name "Glass"
end run'''


def notify_human_input(prompt: str) -> None:
    """Notify on macOS; unsupported platforms and delivery failures are harmless."""
    if sys.platform != "darwin":
        return
    try:
        subprocess.run(
            ["osascript", "-e", _SCRIPT, prompt],
            check=True,
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        logger.warning("Could not deliver the human-input notification", exc_info=True)
