from mcp_connection.stdio import silent_stdio_session
from langchain_mcp_adapters.tools import load_mcp_tools
from mcp_connection.config import PROJECT_ROOT
import asyncio
import sys
import traceback

class GmailMCP:

    def __init__(self):
        self._gmail_task = None
        self.gmail_session = None
        self._gmail_ready = asyncio.Event()
        self._gmail_stop = asyncio.Event()
        self._gmail_error = None
        self.gmail_tools = None

    def get_tools(self):
        return self.gmail_tools

    async def connect(self):
        try:
            if self._gmail_task is None:
                self._gmail_task = asyncio.create_task(
                    self._run_gmail_session(), name="gmail-mcp-session"
                )
            await self._gmail_ready.wait()
            if self._gmail_error is not None:
                await self._gmail_task
        except Exception as e:
            print(f"Exception while connecting to Gmail MCP : {str(e)}")
            traceback.print_exception(e)


    async def _run_gmail_session(self):
        """Own Gmail's context manager for its entire lifetime."""
        try:
            config = self.get_gmail_server_config()
            async with silent_stdio_session(config) as session:
                self.gmail_session = session
                self.gmail_tools = await load_mcp_tools(session)
                self._gmail_ready.set()
                await self._gmail_stop.wait()
        except Exception as e:
            print(f"Exception while creating the Gmail MCP server: {str(e)}")
            traceback.print_exception(e)
            self._gmail_error = exc
            if self._gmail_ready is not None:
                self._gmail_ready.set()
        finally:
            self.gmail_session = None

    def get_gmail_server_config(self):
        return {
            "transport": "stdio",
            "command": sys.executable,
            "args": ["-m", "mcp_connection.gmail_server"],
            "cwd": str(PROJECT_ROOT),
        }    

    async def disconnect(self):
        # Signal the background task to finish
        self._gmail_stop.set()

        try:
            # Wait until the background task finishes
            await self._gmail_task
        except Exception as e:
            print("Exception while disconnecting the Gmail MCP session")
            traceback.print_exception(e)
        finally:
            self._gmail_task = None
            self.gmail_session = None
            self._gmail_ready = None
            self._gmail_stop = None
            self._gmail_error = None
            self.gmail_tools = None