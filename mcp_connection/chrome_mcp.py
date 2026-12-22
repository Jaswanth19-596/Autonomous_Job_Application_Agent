
from mcp_connection.config import CHROME_SERVER_CONFIG
import asyncio
import random
import shutil
from mcp_connection.stdio import silent_stdio_session
from langchain_mcp_adapters.tools import load_mcp_tools
from mcp_connection.chrome import Chrome

class ChromeMCP:
    def __init__(self, ip_address, port, user_profile):
        self._chrome_task = None
        self._chrome_error = None
        self._chrome_mcp_startup_event = asyncio.Event()
        self._chrome_mcp_stop_event = asyncio.Event()
        self.chrome_mcp_session = None
        self.chrome_tools = None
        self.chrome = Chrome(ip_address, port, user_profile)


    async def connect(self):
        try:
            if self.chrome_mcp_session is not None and not await asyncio.to_thread(
                self.chrome.is_chrome_debugger_ready
            ):
                await self.disconnect()


            if self.chrome_mcp_session is None:
                await self._start_chrome_mcp_session()        
        except Exception as e:
            print(f'Exception while connecting to Chrome MCP : {str(e)}')

    def get_tools(self):
        return self.chrome_tools


    async def _start_chrome_mcp_session(self):

        try:
            if self._chrome_task is None:
                # Producing a random port number to open two different chrome profiles
                await self.chrome.ensure_chrome_browser_running()
                self._chrome_task = asyncio.create_task(
                    self._run_chrome_mcp_session(), name="chrome-mcp-session"
                )
            await self._chrome_mcp_startup_event.wait()

            if self._chrome_error is not None:
                error = self._chrome_error
                await self.stop()
                raise error
        except Exception as e:
            print("Exception while Start Chrome MCP session")

    async def _run_chrome_mcp_session(self):
        """Own Chrome's context manager for its entire lifetime."""
        try:
            config = await asyncio.to_thread(self.get_chrome_mcp_server_config)
            async with silent_stdio_session(config) as session:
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
            # Stop the chrome
            await self.chrome.stop()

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
                self._chrome_mcp_startup_event = None
                self._chrome_mcp_stop_event = None
                self._chrome_error = None


    
    def get_chrome_mcp_server_config(self):
        npx = shutil.which("npx")

        if not npx:
            raise RuntimeError("npx is not available in PATH")

        config = CHROME_SERVER_CONFIG = {
            "transport": "stdio",
            "command": "npx",
            "args": [
                "-y",
                "chrome-devtools-mcp@latest",
                f"--browserUrl={self.chrome.url}",
                "--screenshot-format=jpeg",
                "--screenshot-quality=50",
                "--screenshot-max-width=1280",
                "--no-usage-statistics",
                "--categoryExtensions=true",
            ],
        }
        return config
