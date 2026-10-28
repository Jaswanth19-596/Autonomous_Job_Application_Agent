import asyncio
from mcp_connection.mcp_manager import MCPManager

async def main():
    mgr = MCPManager()
    tools = await mgr.start(["sqlite"])
    print([t.name for t in tools])     # should show only the three allowed tools
    await mgr.stop()

asyncio.run(main())