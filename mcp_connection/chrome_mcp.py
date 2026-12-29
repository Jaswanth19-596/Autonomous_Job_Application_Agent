import asyncio
import logging
import shutil
from mcp_connection.stdio import silent_stdio_session
from langchain_mcp_adapters.tools import load_mcp_tools
from playwright.async_api import Error, async_playwright
from contextlib import asynccontextmanager
from urllib.error import URLError
import json
from urllib.request import urlopen
from config import chrome_settings

logger = logging.getLogger(__name__)

class ChromeMCP:
    def __init__(self, ip_address, port, user_profile):
        self._chrome_task = None
        self._chrome_error = None
        self._chrome_mcp_startup_event = asyncio.Event()
        self._chrome_mcp_stop_event = asyncio.Event()
        self._tab_scope_lock = asyncio.Lock()
        self.chrome_mcp_session = None
        self.chrome_tools = None
        self.ip_address = ip_address
        self.port = port
        self.user_profile = user_profile
        self.url = f"http://{ip_address}:{port}"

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
            with urlopen(f"{self.url}/json/version", timeout=5) as response:
                payload = json.load(response)
        except (OSError, URLError, ValueError, json.JSONDecodeError):
            return False
        return bool(payload.get("webSocketDebuggerUrl"))

    async def connect(self):
        retry_limit = chrome_settings.retry_limit

        for attempt in range(retry_limit):
            is_chrome_ready = await asyncio.to_thread(self.is_chrome_debugger_ready)

            if is_chrome_ready:
                break

            if attempt < retry_limit - 1:
                delay = min(2 ** attempt, 30)
                await asyncio.sleep(delay)
        else:
            raise RuntimeError("Chrome is not ready, so Chrome MCP cannot be started")
        
        print("Chrome is ready, Starting the MCP session")

        if self.chrome_mcp_session is None:
            await self._start_chrome_mcp_session()        

    def get_tools(self):
        return self.chrome_tools


    async def _start_chrome_mcp_session(self):
        self._chrome_task = asyncio.create_task(
            self._run_chrome_mcp_session(), name="chrome-mcp-session"
        )

        await self._chrome_mcp_startup_event.wait()

        if self._chrome_error is not None:
            error = self._chrome_error
            await self.disconnect()
            raise RuntimeError(str(error)) from error
    

    async def _run_chrome_mcp_session(self):
        """Own Chrome's context manager for its entire lifetime."""
        try:
            config = await asyncio.to_thread(self.get_chrome_mcp_server_config)
            async with silent_stdio_session(config) as session:
                print("Created the Chrome MCP session")
                self.chrome_mcp_session = session
                self.chrome_tools = await load_mcp_tools(session)
                self._chrome_mcp_startup_event.set()
                await self._chrome_mcp_stop_event.wait()
        except BaseException as exc:
            print("Exception while running chrome mcp session")
            self._chrome_error = exc
            if self._chrome_mcp_startup_event is not None:
                self._chrome_mcp_startup_event.set()
            raise
        finally:
            self.chrome_mcp_session = None

    

    async def disconnect(self):
            # Signal the background task to stop
            self._chrome_mcp_stop_event.set()

            try:
                # Wait until the background task finishes
                await self._chrome_task

            except Exception as e:
                print("Exception while disconnecting the Chrome MCP session")

            finally:
                self.chrome_tools = []
                self.chrome_mcp_session = None
                self._chrome_task = None
                self._chrome_mcp_startup_event = asyncio.Event()
                self._chrome_mcp_stop_event = asyncio.Event()
                self._chrome_error = None
    
    def get_chrome_mcp_server_config(self):
        npx = shutil.which("npx")

        if not npx:
            raise RuntimeError("npx is not available in PATH")
        return {
        "transport": "stdio",
        "command": "npx",
        "args": [
            "-y",
            "chrome-devtools-mcp@latest",
            f"--browserUrl={self.url}",
            "--screenshot-format=jpeg",
            "--screenshot-quality=50",
            "--screenshot-max-width=1280",
            "--no-usage-statistics",
            "--categoryExtensions=true",
        ],
    }
