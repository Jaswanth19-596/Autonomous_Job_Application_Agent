"""Check the SQLite selection-to-queue handoff without external services."""

import inspect
import json
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import unittest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langsmith import tracing_context

from workflow_nodes import node_shared
from workflow_nodes import user_nodes
from prompts import load_prompt


async def direct_progress(_node, _activity, pending, **_kwargs):
    return await pending


class UserRequestToolTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(tracing_context(enabled=False))

    async def test_sqlite_request_tools_include_queue_storage_without_excel_lookups(self):
        sqlite_tool = SimpleNamespace(name="query_jobs")
        model = Mock()
        with ExitStack() as stack:
            start = stack.enter_context(patch.object(
                node_shared.mcp_manager, "start", AsyncMock(return_value=[sqlite_tool]),
            ))
            stack.enter_context(patch.object(node_shared, "model", model))
            stack.enter_context(patch.object(node_shared, "opencode_session_headers", return_value={}))
            stack.enter_context(patch.dict(node_shared.tools_by_name))

            await node_shared.get_custom_model_with_tools(["sqlite", "store_job_urls"])

            start.assert_awaited_once_with(["sqlite"])
            assert model.bind_tools.call_args.kwargs["tools"] == [
                sqlite_tool, node_shared.store_job_urls,
            ]
            assert node_shared.tools_by_name[sqlite_tool.name] is sqlite_tool


    async def test_stored_selection_reaches_request_classifier_as_the_actual_queue(self):
        first = "https://example.com/jobs/first"
        second = "https://example.com/jobs/second"
        tool_call = AIMessage(content="", tool_calls=[{
            "id": "store-selection", "name": "store_job_urls",
            "args": {"job_urls": [second, first, second]},
        }])
        state = {
            "messages": [SystemMessage(content=load_prompt("chat_with_user/system.txt")),
                         HumanMessage(content="Apply to both selected jobs."), tool_call],
            "tool_call_origin": "understand_user_request_node",
            "application_queue": [first],
        }
        response = AIMessage(content="Both selected job URLs are queued.")
        model = Mock(ainvoke=AsyncMock(return_value=response))

        with ExitStack() as stack:
            stack.enter_context(patch.object(node_shared, "await_with_progress", side_effect=direct_progress))
            stack.enter_context(patch.object(node_shared, "log_node_stage"))
            stack.enter_context(patch.object(node_shared, "log_tool_calls"))
            update = await node_shared.tool_node(state)

            assert update["application_queue"] == [first, second]
            assert update["num_jobs_to_process"] == 2
            result = json.loads(update["messages"][0].content)
            assert result["application_queue"] == update["application_queue"]

            state["messages"] += update["messages"]
            state["application_queue"] = update["application_queue"]
            factory = stack.enter_context(patch.object(
                user_nodes, "get_custom_model_with_tools", AsyncMock(return_value=model),
            ))
            stack.enter_context(patch.object(user_nodes, "await_with_progress", side_effect=direct_progress))
            stack.enter_context(patch.object(user_nodes, "print_message"))
            jev = stack.enter_context(patch.object(
                user_nodes, "use_jev", return_value={"action": {"choice": "APPLY_FOR_JOBS"}},
            ))

            decision = await inspect.unwrap(user_nodes.understand_user_request_node)(state)

            factory.assert_awaited_once_with(["sqlite", "store_job_urls"])
            assert json.loads(jev.call_args.args[0])["application_queue"] == [first, second]
            assert decision["user_node_decision"] == "APPLY_FOR_JOBS"
            assert decision["messages"] == [response]
