"""Find Node, launch the dedicated Chrome profile, and close its browser."""

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
import shutil
from subprocess import DEVNULL, Popen, TimeoutExpired, run
from urllib.error import URLError
from urllib.request import urlopen
from functools import partial
from mcp_connection.config import (
    CHROME_BINARY_PATH,
    CHROME_DEBUG_PORT,
    CHROME_DEBUG_PROFILE
)
from playwright.async_api import Error, async_playwright
from pathlib import Path


logger = logging.getLogger(__name__)


class Chrome:

    def __init__(self, ip_address, port_number, user_profile):
        self.ip_address = ip_address
        self.port_number = port_number
        self.user_profile = Path(f'Users/jaswanth/chrome-profiles/{user_profile}')
        self.url = f"http://{self.ip_address}:{self.port_number}"
        self.chrome_binary_path = CHROME_BINARY_PATH
        self.process = None
        self._tab_scope_lock = asyncio.Lock()

    @asynccontextmanager
    async def job_tabs(self):
        """Close tabs opened during one job in this worker's dedicated browser."""
        async with self._tab_scope_lock, async_playwright() as playwright:
            try:
                browser = await playwright.chromium.connect_over_cdp(
                    self.url, timeout=5_000, no_defaults=True
                )
            except Error:
                logger.warning("Could not connect to Chrome for job tab cleanup", exc_info=True)
                yield
                return

            existing_pages = {page for context in browser.contexts for page in context.pages}
            try:
                yield
            finally:
                if browser.is_connected():
                    for context in browser.contexts:
                        pages = set(context.pages)
                        job_pages = pages - existing_pages
                        if job_pages and job_pages == pages:
                            # Keep the Chrome window alive when the job owns every tab.
                            try:
                                await asyncio.wait_for(context.new_page(), timeout=5)
                            except (Error, TimeoutError):
                                logger.warning("Could not open a blank tab for Chrome cleanup", exc_info=True)
                                continue
                        for page in job_pages:
                            try:
                                await asyncio.wait_for(page.close(), timeout=5)
                            except (Error, TimeoutError):
                                logger.warning("Could not close a job tab", exc_info=True)

    def is_chrome_debugger_ready(self) -> bool:
        """Return whether the chrome debugger is open or not."""
        try:
            with urlopen(f"{self.url}/json/version", timeout=1) as response:
                payload = json.load(response)
        except (OSError, URLError, ValueError, json.JSONDecodeError):
            return False
        return bool(payload.get("webSocketDebuggerUrl"))

    

    async def ensure_chrome_browser_running(self) -> None:
        """Start the dedicated Chrome profile and wait until DevTools is reachable."""
        try:
            if await asyncio.to_thread(self.is_chrome_debugger_ready):
                return

            if not self.chrome_binary_path.is_file():
                raise RuntimeError(
                    f"Google Chrome was not found at {self.chrome_binary_path}. "
                    "Set JOB_AGENT_CHROME_BINARY to its executable path."
                )

            self.user_profile.mkdir(parents=True, exist_ok=True)

            self.process = Popen(
                [
                    str(self.chrome_binary_path),
                    "--headless",
                    f"--remote-debugging-address={self.ip_address}",
                    f"--remote-debugging-port={self.port_number}",
                    f"--user-data-dir={str(Path(CHROME_DEBUG_PROFILE, self.user_profile))}",
                ],
                stdout=DEVNULL,
                stderr=DEVNULL,
                start_new_session=True,
            )

            for _ in range(20):
                if await asyncio.to_thread(self.is_chrome_debugger_ready):
                    return
                await asyncio.sleep(0.5)

            raise RuntimeError(
                f"Chrome did not expose DevTools at {self.ip_address}:{self.port_number}/json/version. "
                f"Port {self.port_number} may be in use by another process."
            )

        except Exception as e:
            print(f"Exception while Ensuring Chrome Browser running {str(e)}")
            raise e

    async def stop(self):
        if self.process is None:
            return

        if self.process.poll() is not None:
            self.process = None
            return

        # Request graceful process termination.
        self.process.terminate()

        try:
            await asyncio.wait_for(
                asyncio.to_thread(self.process.wait),
                timeout=10,
            )
        except asyncio.TimeoutError:
            # Force termination if Chrome doesn't exit.
            self.process.kill()
            await asyncio.to_thread(self.process.wait)

        self.process = None
