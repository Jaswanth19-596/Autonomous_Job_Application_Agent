from mcp_connection.stdio import silent_stdio_session
import asyncio
from langchain_mcp_adapters.tools import load_mcp_tools
from pathlib import Path
import traceback
from config import database_settings

DEFAULT_DATABASE_PATH = database_settings.database_path


class SqliteMCP:

    def __init__(self, database_path: str | Path = DEFAULT_DATABASE_PATH):
        self._database_path = database_path
        self._sqlite_ready = asyncio.Event()
        self._sqlite_stop = asyncio.Event()
        self._sqlite_error = None
        self._sqlite_task = None
        self._sqlite_tools = None
        self._sqlite_session = None

    def get_tools(self):
        return self._sqlite_tools

    async def connect(self):
        try:
            if self._sqlite_task is None:            
                self._sqlite_task = asyncio.create_task(
                    self._run_sqlite_session(), name = "sqlite-mcp-session"
                )

            await self._sqlite_ready.wait()
            if self._sqlite_error is not None:
                await self._sqlite_task
        except Exception as e:
            print(f"Exception while connecting to SQLITE MCP: {str(e)}")
            traceback.print_exception(e)

    async def _run_sqlite_session(self):
        try:
            config = self.get_sqlite_mcp_server_config()
            async with silent_stdio_session(config) as session:
                self._sqlite_session = session
                self._sqlite_tools = await load_mcp_tools(session)
                self._sqlite_ready.set()
                await self._sqlite_stop.wait()
        except BaseException as e:
            self._sqlite_error = e
            traceback.print_exception(e)
            if self._sqlite_ready is not None:
                self._sqlite_ready.set()
        finally:
            self.sqlite_session = None

    def get_sqlite_mcp_server_config(self):
        return {
                "transport": "stdio",         
                "command": "npx",
                "args": ["-y", "mcp-sqlite@1.0.9", str(self._database_path)],
            }

    async def disconnect(self):
        if self._sqlite_task is None:
            return

        # Signal the background task to stop
        self._sqlite_stop.set()
        
        try:
        # Wait until the background task is stopped
            await self._sqlite_task
        except Exception as e:
            print(f"Exception while disconnecting the sqlite session: {str(e)}")
            traceback.print_exception(e)

        finally:
            self._sqlite_ready = None
            self._sqlite_stop = None
            self._sqlite_error = None
            self._sqlite_task = None
