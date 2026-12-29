"""Start and stop the agent's MCP connections.

Chrome's session lives in its owner task. Gmail uses stateless HTTP requests.
"""

import asyncio


class MCPClient:
    """Provide tools while owner tasks manage each session's lifetime."""

    def __init__(self, chrome_mcp = None, gmail_mcp = None, sqlite_mcp = None):

        self.chrome_mcp = chrome_mcp
        self.gmail_mcp = gmail_mcp
        self.sqlite_mcp = sqlite_mcp

    async def connect(self):
        if self.gmail_mcp:
            await self.gmail_mcp.connect()
        try:
            await asyncio.gather(
                *[
                    self.chrome_mcp.connect() if self.chrome_mcp else asyncio.sleep(0),
                    self.sqlite_mcp.connect() if self.sqlite_mcp else asyncio.sleep(0),
                ]
            )
        except Exception as e:
            print(f"Exception while connecting to MCP servers {str(e)}")
            raise e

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
