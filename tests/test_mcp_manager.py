"""Exercise session ownership and cleanup without Chrome, Gmail, or OAuth."""

import asyncio
from contextlib import asynccontextmanager, ExitStack
import unittest
from unittest.mock import AsyncMock, Mock, patch

from mcp_connection import mcp_manager


class MCPManagerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.entered = {}
        self.exited = {}
        self.sessions = {name: object() for name in ("chrome", "gmail")}
        self.tools = {name: [object()] for name in self.sessions}

        @asynccontextmanager
        async def session(name):
            self.entered.setdefault(name, []).append(asyncio.current_task())
            try:
                yield self.sessions[name]
            finally:
                self.exited.setdefault(name, []).append(asyncio.current_task())

        self.client = Mock(connections={})
        self.client.session.side_effect = session
        self.stack.enter_context(patch.object(
            mcp_manager, "MultiServerMCPClient", return_value=self.client,
        ))
        self.stack.enter_context(patch.object(
            mcp_manager, "silent_stdio_session", side_effect=lambda _: session("chrome"),
        ))
        self.stack.enter_context(patch.object(
            mcp_manager, "chrome_server_config", return_value={},
        ))
        self.gmail_config = self.stack.enter_context(patch.object(
            mcp_manager, "get_gmail_server_config", return_value={"transport": "stdio"},
        ))
        self.stack.enter_context(patch.object(
            mcp_manager, "ensure_chrome_debugger", new_callable=AsyncMock,
        ))
        self.close_browser = self.stack.enter_context(patch.object(
            mcp_manager, "close_chrome_debugger", new_callable=AsyncMock,
        ))
        self.ready = self.stack.enter_context(patch.object(
            mcp_manager, "chrome_debugger_is_ready", return_value=True,
        ))

        async def load_tools(session):
            for name, candidate in self.sessions.items():
                if session is candidate:
                    return self.tools[name]
            raise AssertionError("Unexpected session")

        self.load_tools = self.stack.enter_context(patch.object(
            mcp_manager, "load_mcp_tools", side_effect=load_tools,
        ))
        self.manager = mcp_manager.MCPManager()
        self.addAsyncCleanup(self.manager.stop)

    async def test_sessions_keep_the_same_owner_across_workflow_tasks(self):
        tools = await asyncio.create_task(self.manager.start(["chrome", "gmail"]))
        self.assertEqual(tools, self.tools["chrome"] + self.tools["gmail"])
        chrome_owner = self.manager.chrome_task
        gmail_owner = self.manager.gmail_task
        self.assertIsNot(chrome_owner, gmail_owner)

        self.assertEqual(
            await asyncio.create_task(self.manager.start(["chrome", "gmail"])), tools,
        )
        self.gmail_config.assert_called_once()
        await asyncio.create_task(self.manager.stop())

        self.assertEqual(self.entered, {"chrome": [chrome_owner], "gmail": [gmail_owner]})
        self.assertEqual(self.exited, self.entered)
        self.assertIsNone(self.manager.chrome_session)
        self.assertIsNone(self.manager.gmail_session)
        self.assertEqual(self.manager.get_tools(["chrome", "gmail"]), [])
        self.assertNotIn("gmail", self.client.connections)

    async def test_browser_reset_keeps_gmail_alive_and_allows_chrome_restart(self):
        await self.manager.start(["chrome", "gmail"])
        gmail_owner = self.manager.gmail_task
        chrome_owner = self.manager.chrome_task
        await asyncio.create_task(self.manager.close_browser())

        self.close_browser.assert_awaited_once()
        self.assertEqual(self.exited, {"chrome": [chrome_owner]})
        self.assertIs(self.manager.gmail_task, gmail_owner)
        self.assertFalse(gmail_owner.done())
        self.assertEqual(self.manager.get_tools(["gmail"]), self.tools["gmail"])

        await self.manager.start(["chrome"])
        self.assertIsNot(self.manager.chrome_task, chrome_owner)
        self.assertEqual(len(self.entered["chrome"]), 2)
        self.assertIs(self.manager.gmail_task, gmail_owner)

    async def test_disconnected_chrome_session_is_replaced(self):
        await self.manager.start(["chrome", "gmail"])
        chrome_owner = self.manager.chrome_task
        gmail_owner = self.manager.gmail_task
        self.ready.return_value = False

        self.assertEqual(await self.manager.start(["chrome"]), self.tools["chrome"])
        self.assertEqual(self.exited["chrome"], [chrome_owner])
        self.assertIsNot(self.manager.chrome_task, chrome_owner)
        self.assertIs(self.manager.gmail_task, gmail_owner)

    async def test_chrome_startup_error_closes_session_and_can_retry(self):
        self.load_tools.side_effect = RuntimeError("Tool loading failed")
        with self.assertRaisesRegex(RuntimeError, "Tool loading failed"):
            await self.manager.start(["chrome"])

        self.assertEqual(self.exited["chrome"], self.entered["chrome"])
        self.assertIsNone(self.manager.chrome_task)
        self.assertIsNone(self.manager.chrome_session)
        self.assertEqual(self.manager.get_tools(["chrome"]), [])

        self.load_tools.side_effect = None
        self.load_tools.return_value = self.tools["chrome"]
        self.assertEqual(await self.manager.start(["chrome"]), self.tools["chrome"])


if __name__ == "__main__":
    unittest.main()
