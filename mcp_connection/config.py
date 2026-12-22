"""Environment settings and launch arguments for the agent's MCP servers."""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent

CHROME_BINARY_PATH = Path(
    os.getenv(
        "JOB_AGENT_CHROME_BINARY",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    )
)
CHROME_DEBUG_PROFILE = Path(
    os.getenv("JOB_AGENT_CHROME_PROFILE", str(Path.home() / "chrome-debug-profile"))
).expanduser().resolve()
GMAIL_TOKEN_PATH = Path(
    os.getenv("JOB_AGENT_GMAIL_TOKEN_PATH", str(PROJECT_ROOT / "user" / "gmail_token.json"))
)


def chrome_profile_path(profile: str) -> Path:
    path = CHROME_DEBUG_PROFILE / profile
    # Reuse profiles created under the old layout so existing sign-ins carry over.
    home = Path.home()
    legacy_path = CHROME_DEBUG_PROFILE / home.relative_to(home.anchor) / "chrome-profiles" / profile
    if not path.exists() and legacy_path.is_dir():
        return legacy_path
    return path


def chrome_server_config(browser_url: str) -> dict:
    return {
        "transport": "stdio",
        "command": "npx",
        "args": [
            "-y",
            "chrome-devtools-mcp@latest",
            f"--browserUrl={browser_url}",
            "--screenshot-format=jpeg",
            "--screenshot-quality=50",
            "--screenshot-max-width=1280",
            "--no-usage-statistics",
            "--categoryExtensions=true",
        ],
    }
