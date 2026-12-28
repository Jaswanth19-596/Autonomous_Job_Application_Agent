"""Connect the workflows to Google's stateless Gmail MCP server."""

import asyncio
import json
from functools import partial
from itertools import count
from typing import Any

import httpx
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from langchain_core.tools import StructuredTool, ToolException

from mcp_connection.gmail_auth import load_gmail_credentials


GMAIL_MCP_URL = "https://gmailmcp.googleapis.com/mcp/v1"
PROTOCOL_VERSION = "2026-07-28"
CLIENT_METADATA = {
    "io.modelcontextprotocol/protocolVersion": PROTOCOL_VERSION,
    "io.modelcontextprotocol/clientInfo": {"name": "JobApplicationAgent", "version": "0.1.0"},
    "io.modelcontextprotocol/clientCapabilities": {},
}
GMAIL_TOOLS = {"search_threads", "get_thread", "get_message", "list_drafts", "get_draft", "create_draft"}


class GmailMCP:
    def __init__(self):
        self._client: httpx.AsyncClient | None = None
        self._credentials = None
        self._auth_lock = asyncio.Lock()
        self._request_ids = count(1)
        self._tools: list[StructuredTool] = []

    def get_tools(self) -> list[StructuredTool]:
        return self._tools

    async def connect(self) -> None:
        self._credentials = load_gmail_credentials()
        self._client = httpx.AsyncClient(
            timeout=20,
            headers={
                "Accept": "application/json, text/event-stream",
                "Accept-Language": "en-US",
                "MCP-Protocol-Version": PROTOCOL_VERSION,
            },
        )
        try:
            tools = {}
            params: dict[str, Any] = {"_meta": CLIENT_METADATA}
            while True:
                page = await self._request("tools/list", params)
                for tool in page["tools"]:
                    name = tool["name"]
                    if name in GMAIL_TOOLS:
                        tools[name] = StructuredTool.from_function(
                            coroutine=partial(self._call_tool, name),
                            name=name,
                            description=tool["description"],
                            args_schema=tool["inputSchema"],
                        )
                cursor = page.get("nextCursor")
                if not cursor:
                    break
                params["cursor"] = cursor
            missing = GMAIL_TOOLS.difference(tools)
            if missing:
                raise RuntimeError(f"Gmail MCP did not expose: {', '.join(sorted(missing))}")
            self._tools = list(tools.values())
        except BaseException:
            await self.disconnect()
            raise

    async def disconnect(self) -> None:
        self._tools = []
        self._credentials = None
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if self._client is None or self._credentials is None:
            raise RuntimeError("Gmail MCP is disconnected.")

        headers = {"Mcp-Method": method}
        if method == "tools/call":
            headers["Mcp-Name"] = params["name"]

        try:
            async with self._auth_lock:
                await asyncio.to_thread(
                    self._credentials.before_request,
                    partial(Request(), timeout=20),
                    "POST",
                    GMAIL_MCP_URL,
                    headers,
                )
        except RefreshError as exc:
            raise RuntimeError(
                "Could not refresh Gmail credentials. Reauthorize with python -m mcp_connection.gmail_auth."
            ) from exc
        request_id = next(self._request_ids)
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        async with self._client.stream("POST", GMAIL_MCP_URL, headers=headers, json=payload) as response:
            if not response.is_success:
                await response.aread()
                try:
                    body = response.json()
                except ValueError:
                    body = None
                error = body.get("error") if isinstance(body, dict) else None
                detail = error.get("message") if isinstance(error, dict) else None
                message = f"Gmail MCP {method} failed (HTTP {response.status_code})."
                if detail:
                    message += f" {detail}"
                elif response.status_code in (401, 403):
                    message += " Check that Gmail MCP is enabled and the OAuth client is configured for an AI agent."
                raise RuntimeError(message)
            if response.headers.get("content-type", "").split(";", 1)[0] == "text/event-stream":
                event_data = []
                async for line in response.aiter_lines():
                    if line.startswith("data:"):
                        event_data.append(line[5:].lstrip(" "))
                    elif not line and event_data:
                        reply = json.loads("\n".join(event_data))
                        if reply.get("id") == request_id:
                            break
                        event_data.clear()
                else:
                    raise RuntimeError(f"Gmail MCP did not return an SSE response for {method}.")
            else:
                await response.aread()
                reply = response.json()

        if reply.get("id") != request_id:
            raise RuntimeError(f"Gmail MCP returned a mismatched response for {method}.")
        if error := reply.get("error"):
            if error.get("code") == -32021:
                raise ToolException("Google requires interactive approval for this Gmail action.")
            raise ToolException(f"Gmail MCP {method} failed: {error['message']}")
        return reply["result"]

    async def _call_tool(self, tool_name: str, **arguments) -> str:
        result = await self._request(
            "tools/call", {"name": tool_name, "arguments": arguments, "_meta": CLIENT_METADATA}
        )
        if result.get("resultType") == "input_required":
            raise ToolException("Google requires interactive approval for this Gmail action.")
        content = "\n".join(
            item["text"] for item in result.get("content", []) if item.get("type") == "text"
        )
        if result.get("isError"):
            raise ToolException(content or f"Gmail MCP {tool_name} failed.")
        if "structuredContent" in result:
            return json.dumps(result["structuredContent"], ensure_ascii=False)
        return content
