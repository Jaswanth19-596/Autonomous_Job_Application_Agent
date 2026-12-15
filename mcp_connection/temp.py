from mcp_connection.chrome import ensure_chrome_browser_running


async def main():
    await ensure_chrome_browser_running("127.0.0.1", 4444)
    print("Opened chrome at 1000 PORT")
    await ensure_chrome_browser_running("127.0.0.1", 4444)
    print("Opened chrome at 2000 PORT")


import asyncio

asyncio.run(main())