"""Start, own, and stop the agent's persistent Chrome and Gmail MCP sessions.

Each session is opened and closed by the same background task. Workflow nodes
request tools or signal shutdown; they never take ownership of a session's
async context manager. This keeps MCP's AnyIO cancel scopes in their owner task.

Configuration lives in config.py; browser processes, OAuth, and MCP transport
live in chrome.py, gmail_auth.py, and stdio.py respectively.
"""

import asyncio


class MCPClient:
    """Provide tools while owner tasks manage each session's lifetime."""

    def __init__(self, chrome_mcp = None, gmail_mcp = None, sqlite_mcp = None):

        self.chrome_mcp = chrome_mcp
        self.gmail_mcp = gmail_mcp
        self.sqlite_mcp = sqlite_mcp

    async def connect(self):
        try:
            await asyncio.gather(
                *[
                    self.chrome_mcp.connect() if self.chrome_mcp else asyncio.sleep(0),
                    self.gmail_mcp.connect() if self.gmail_mcp else asyncio.sleep(0),
                    self.sqlite_mcp.connect() if self.sqlite_mcp else asyncio.sleep(0),
                ]
            )
        except Exception as e:
            print(f"Exception while connecting to MCP servers {str(e)}")

    def get_tools(self, servers_to_use: list[str]) -> list:
        tools = []
        if "chrome" in servers_to_use:
            tools += self.chrome_mcp.get_tools()
        if "gmail" in servers_to_use:
            tools += self.gmail_mcp.get_tools()
        if "sqlite" in servers_to_use:
            tools += self.sqlite_mcp.get_tools()
        return tools

    async def disconnect(self):
        await asyncio.gather(*(
            server.disconnect()
            for server in (self.chrome_mcp, self.gmail_mcp, self.sqlite_mcp)
            if server is not None
        ))
