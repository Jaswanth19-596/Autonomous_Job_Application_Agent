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
# Keep the agent's DevTools instance separate from normal Chrome and any other
# local automation that may use Chrome's conventional debugging port.
CHROME_DEBUG_PORT = int(os.getenv("JOB_AGENT_CHROME_PORT", "9223"))
CHROME_DEBUG_URL = f"http://127.0.0.1:{CHROME_DEBUG_PORT}"
CHROME_DEBUG_PROFILE = Path(
    os.getenv("JOB_AGENT_CHROME_PROFILE", str(Path.home() / "chrome-debug-profile"))
)
GMAIL_TOKEN_PATH = Path(
    os.getenv("JOB_AGENT_GMAIL_TOKEN_PATH", str(PROJECT_ROOT / "user" / "gmail_token.json"))
)


CHROME_SERVER_CONFIG = {
    "transport": "stdio",
    "command": "npx",
    "args": [
        "-y",
        "chrome-devtools-mcp@latest",
        f"--browserUrl={CHROME_DEBUG_URL}",
        "--screenshot-format=jpeg",
        "--screenshot-quality=50",
        "--screenshot-max-width=1280",
        "--no-usage-statistics",
        "--categoryExtensions=true",
    ],
}
