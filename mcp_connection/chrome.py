"""Find Node, launch the dedicated Chrome profile, and close its browser."""

import asyncio
import json
import os
from pathlib import Path
import shutil
from subprocess import DEVNULL, Popen, TimeoutExpired, run
from urllib.error import URLError
from urllib.request import urlopen

from mcp_connection.config import (
    CHROME_BINARY,
    CHROME_DEBUG_PORT,
    CHROME_DEBUG_PROFILE,
    CHROME_DEBUG_URL,
    CHROME_SERVER_CONFIG,
)


def chrome_server_config():
    """Use a supported Node runtime even when launched outside an nvm shell."""
    configured = os.getenv("JOB_AGENT_NODE_BINARY")
    current = shutil.which("node")
    candidates = [Path(configured)] if configured else (
        ([Path(current)] if current else [])
        + sorted((Path.home() / ".nvm/versions/node").glob("*/bin/node"), reverse=True)
    )
    for node in candidates:
        try:
            result = run([str(node), "--version"], capture_output=True, text=True, timeout=5)
            major, minor, *_ = map(int, result.stdout.strip().lstrip("v").split("."))
            if result.returncode or not (
                (major == 20 and minor >= 19) or (major == 22 and minor >= 12)
                or (major >= 24 and major % 2 == 0)
            ):
                continue
        except (OSError, ValueError, TimeoutExpired):
            continue
        npx = node.parent / "npx"
        if not npx.is_file():
            continue
        config = dict(CHROME_SERVER_CONFIG)
        config["command"] = str(npx)
        config["env"] = {**os.environ, "PATH": str(node.parent) + os.pathsep + os.environ.get("PATH", "")}
        return config
    raise RuntimeError(
        "Browser MCP requires Node 20.19+, 22.12+, or a newer LTS with npx. "
        "Set JOB_AGENT_NODE_BINARY to a compatible Node executable."
    )

def chrome_debugger_is_ready() -> bool:
    """Return whether the configured endpoint is a Chrome DevTools server."""
    try:
        with urlopen(f"{CHROME_DEBUG_URL}/json/version", timeout=1) as response:
            payload = json.load(response)
    except (OSError, URLError, ValueError, json.JSONDecodeError):
        return False
    return bool(payload.get("webSocketDebuggerUrl"))

async def ensure_chrome_debugger() -> None:
    """Start the dedicated Chrome profile and wait until DevTools is reachable."""
    if await asyncio.to_thread(chrome_debugger_is_ready):
        return

    if not CHROME_BINARY.is_file():
        raise RuntimeError(
            f"Google Chrome was not found at {CHROME_BINARY}. "
            "Set JOB_AGENT_CHROME_BINARY to its executable path."
        )

    CHROME_DEBUG_PROFILE.mkdir(parents=True, exist_ok=True)
    Popen(
        [
            str(CHROME_BINARY),
            # "--headless",
            "--remote-debugging-address=127.0.0.1",
            f"--remote-debugging-port={CHROME_DEBUG_PORT}",
            f"--user-data-dir={CHROME_DEBUG_PROFILE}",
        ],
        stdout=DEVNULL,
        stderr=DEVNULL,
        start_new_session=True,
    )

    for _ in range(20):
        if await asyncio.to_thread(chrome_debugger_is_ready):
            return
        await asyncio.sleep(0.5)

    raise RuntimeError(
        f"Chrome did not expose DevTools at {CHROME_DEBUG_URL}/json/version. "
        f"Port {CHROME_DEBUG_PORT} may be in use by another process."
    )

async def close_chrome_debugger() -> None:
    """Gracefully exit only Chrome at the agent's dedicated debugging endpoint.

    Browser.close exits the entire browser, including extension processes;
    closing tabs or disconnecting a CDP client does not. Keep the profile on
    disk so the next launch can reuse saved authentication.
    """
    if not await asyncio.to_thread(chrome_debugger_is_ready):
        return

    from playwright.async_api import Error, async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.connect_over_cdp(
            CHROME_DEBUG_URL, timeout=10_000
        )
        session = await browser.new_browser_cdp_session()
        try:
            await asyncio.wait_for(session.send("Browser.close"), timeout=10)
        except Error:
            # Chrome can disconnect before acknowledging its own shutdown.
            if browser.is_connected():
                raise

    for _ in range(40):
        if not await asyncio.to_thread(chrome_debugger_is_ready):
            return
        await asyncio.sleep(0.25)
    raise RuntimeError("Dedicated Chrome did not shut down; next job was not started.")
