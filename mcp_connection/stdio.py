"""Open a Chrome MCP session with workspace roots and quiet diagnostics."""

from contextlib import asynccontextmanager
import os
from tempfile import TemporaryFile

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client

from mcp_connection.config import PROJECT_ROOT


async def list_workspace_roots(_: object) -> types.ListRootsResult:
    """Allow Chrome DevTools MCP to read only files from this project."""
    return types.ListRootsResult(
        roots=[
            types.Root(
                uri=PROJECT_ROOT.as_uri(),
                name=PROJECT_ROOT.name,
            )
        ]
    )


@asynccontextmanager
async def silent_stdio_session(server_config):
    """Create one Chrome MCP session without forwarding server diagnostics."""
    params = StdioServerParameters(
        command=server_config["command"],
        args=server_config["args"],
        env=server_config.get("env"),
        cwd=server_config.get("cwd"),
    )
    # Keep diagnostics quiet on success, but preserve startup failures.
    with TemporaryFile(mode="w+b") as stderr:
        initialized = False
        try:
            async with stdio_client(params, errlog=stderr) as (read, write):
                async with ClientSession(
                    read,
                    write,
                    list_roots_callback=list_workspace_roots,
                ) as session:
                    await session.initialize()
                    initialized = True
                    yield session
        except Exception as exc:
            if initialized:
                raise
            stderr.seek(0, os.SEEK_END)
            size = stderr.tell()
            stderr.seek(max(0, size - 8192))
            diagnostics = stderr.read().decode("utf-8", errors="replace").strip()
            raise RuntimeError(
                "Browser MCP server failed to initialize. "
                + (diagnostics or str(exc))
            ) from exc
