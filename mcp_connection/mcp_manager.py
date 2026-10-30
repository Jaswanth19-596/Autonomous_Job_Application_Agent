"""Start, own, and stop the agent's persistent Chrome and Gmail MCP sessions.

Each session is opened and closed by the same background task. Workflow nodes
request tools or signal shutdown; they never take ownership of a session's
async context manager. This keeps MCP's AnyIO cancel scopes in their owner task.

Configuration lives in config.py; browser processes, OAuth, and MCP transport
live in chrome.py, gmail_auth.py, and stdio.py respectively.
"""

import asyncio

from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools

from mcp_connection.chrome import (
    chrome_debugger_is_ready,
    chrome_server_config,
    close_chrome_debugger,
    ensure_chrome_debugger,
)
from mcp_connection.gmail_auth import get_gmail_server_config
from mcp_connection.stdio import silent_stdio_session


class MCPManager:
    """Provide tools while owner tasks manage each session's lifetime."""

    def __init__(self):
        self.mcp_client = MultiServerMCPClient({})

        self.gmail_tools = []
        self.chrome_tools = []
        self.sqlite_tools = []

        self.chrome_session = None
        self.gmail_session = None
        self.sqlite_session = None

        self._chrome_task = None
        self._gmail_task = None
        self._sqlite_task = None

        self._chrome_ready = None
        self._gmail_ready = None
        self._sqlite_ready = None

        self._chrome_stop = None
        self._gmail_stop = None
        self._sqlite_stop = None

        self._chrome_error = None
        self._gmail_error = None
        self._sqlite_error = None

    async def start(self, servers_to_use: list[str]) -> list:
        """Start requested persistent sessions in manager-owned tasks."""
        if "chrome" in servers_to_use:

            # If chrome is already open, close it
            if self.chrome_session is not None and not await asyncio.to_thread(
                chrome_debugger_is_ready
            ):
                await self._stop_chrome_session()

            # start the chorme session
            if self.chrome_session is None:
                await self._ensure_chrome_session()

        if "gmail" in servers_to_use and self.gmail_session is None:
            self.mcp_client.connections["gmail"] = get_gmail_server_config()
            await self._ensure_gmail_session()

        if "sqlite" in servers_to_use and self.sqlite_session is None:
            self.mcp_client.connections["sqlite"] = {
                "transport": "stdio",          # "transport", not "type"
                "command": "npx",
                "args": ["-y", "mcp-sqlite@1.0.9", "/Users/jaswanth/mydocs/myprojects/JobApplicationAgent/jobs.db",],
            }
            await self._ensure_sqlite_session()

        return self.get_tools(servers_to_use)

    def get_tools(self, servers_to_use: list[str]) -> list:
        tools = []
        if "chrome" in servers_to_use:
            tools += self.chrome_tools
        if "gmail" in servers_to_use:
            tools += self.gmail_tools
        if "sqlite" in servers_to_use:
            tools += self.sqlite_tools
        return tools

    async def close_browser(self):
        """Release MCP collectors, then exit the dedicated browser between jobs."""
        await self._stop_chrome_session()
        await close_chrome_debugger()

    async def stop(self):
        """Close persistent MCP sessions and the dedicated Chrome browser."""
        errors = []

        for task, stop_event in (
            (self.chrome_task, self._chrome_stop),
            (self.gmail_task, self._gmail_stop),
            (self._sqlite_task, self._sqlite_stop),
        ):
            if task is None:
                continue
            stop_event.set()
            try:
                await task
            except BaseException as exc:
                errors.append(exc)

        self.chrome_tools = []
        self.gmail_tools = []
        self._chrome_task = None
        self._gmail_task = None
        self._chrome_ready = None
        self._gmail_ready = None
        self._chrome_stop = None
        self._gmail_stop = None
        self.mcp_client.connections.pop("gmail", None)
        self.sqlite_tools = []
        self._sqlite_task = None
        self._sqlite_ready = None
        self._sqlite_stop = None
        self.mcp_client.connections.pop("sqlite", None)

        # Disconnecting MCP does not exit the independently launched Chrome.
        # Attempt browser cleanup even if a session failed during shutdown.
        try:
            await close_chrome_debugger()
        except BaseException as exc:
            errors.append(exc)

        if errors:
            raise errors[0]

    @property
    def chrome_task(self):
        return self._chrome_task

    @property
    def gmail_task(self):
        return self._gmail_task

    async def _run_chrome_session(self):
        """Own Chrome's context manager for its entire lifetime."""
        try:
            config = await asyncio.to_thread(chrome_server_config)
            async with silent_stdio_session(config) as session:
                self.chrome_session = session
                self.chrome_tools = await load_mcp_tools(session)
                self._chrome_ready.set()
                await self._chrome_stop.wait()
        except BaseException as exc:
            self._chrome_error = exc
            if self._chrome_ready is not None:
                self._chrome_ready.set()
            raise
        finally:
            self.chrome_session = None

    async def _run_gmail_session(self):
        """Own Gmail's context manager for its entire lifetime."""
        try:
            async with self.mcp_client.session("gmail") as session:
                self.gmail_session = session
                self.gmail_tools = await load_mcp_tools(session)
                self._gmail_ready.set()
                await self._gmail_stop.wait()
        except BaseException as exc:
            self._gmail_error = exc
            if self._gmail_ready is not None:
                self._gmail_ready.set()
            raise
        finally:
            self.gmail_session = None

    async def _run_sqlite_session(self):
        try:
            async with self.mcp_client.session("sqlite") as session:
                self.sqlite_session = session
                self.sqlite_tools = await load_mcp_tools(session)
                self._sqlite_ready.set()
                await self._sqlite_stop.wait()
        except BaseException as exc:
            self._sqlite_error = exc
            if self._sqlite_ready is not None:
                self._sqlite_ready.set()
            raise
        finally:
            self.sqlite_session = None


    async def _ensure_chrome_session(self):
        if self._chrome_task is None:
            await ensure_chrome_debugger()
            self._chrome_ready = asyncio.Event()
            self._chrome_stop = asyncio.Event()
            self._chrome_error = None
            self._chrome_task = asyncio.create_task(
                self._run_chrome_session(), name="chrome-mcp-session"
            )

        await self._chrome_ready.wait()
        if self._chrome_error is not None:
            error = self._chrome_error
            await self._stop_chrome_session()
            raise error

    async def _stop_chrome_session(self):
        """Close a stale Chrome MCP session without disturbing Gmail."""
        task = self._chrome_task
        stop_event = self._chrome_stop
        if task is None or stop_event is None:
            return

        stop_event.set()
        try:
            await task
        except BaseException:
            # A broken browser session is being replaced, so its shutdown
            # exception is not useful to callers.
            pass
        finally:
            self.chrome_tools = []
            self.chrome_session = None
            self._chrome_task = None
            self._chrome_ready = None
            self._chrome_stop = None
            self._chrome_error = None

    async def _ensure_gmail_session(self):
        if self._gmail_task is None:
            self._gmail_ready = asyncio.Event()
            self._gmail_stop = asyncio.Event()
            self._gmail_error = None
            self._gmail_task = asyncio.create_task(
                self._run_gmail_session(), name="gmail-mcp-session"
            )

        await self._gmail_ready.wait()
        if self._gmail_error is not None:
            await self._gmail_task

    async def _ensure_sqlite_session(self):
        if self._sqlite_task is None:
            self._sqlite_ready = asyncio.Event()
            self._sqlite_stop = asyncio.Event()
            self._sqlite_error = None
            self._sqlite_task = asyncio.create_task(
                self._run_sqlite_session(), name = "sqlite-mcp-session"
            )

        await self._sqlite_ready.wait()
        if self._sqlite_error is not None:
            await self._sqlite_task
