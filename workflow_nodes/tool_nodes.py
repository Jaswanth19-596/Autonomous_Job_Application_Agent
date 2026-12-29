


"""Execute tool calls requested by workflow nodes."""

import asyncio
import logging

from langchain_core.messages import ToolMessage
from langgraph.runtime import Runtime

from config import workflow_settings
from utilities.contexts import AppContext
from utilities.custom_tools import get_perform_login_tools
from utilities.terminal_progress import log_node_stage, log_tool_calls
from workflow_observability import append_run_event, await_with_progress, log_node_execution


logger = logging.getLogger(__name__)


@log_node_execution
async def tool_node(state, runtime: Runtime[AppContext]):
    await append_run_event(state, runtime, "tool_node", "Executing tools for the current application stage.")
    origin_node = state["tool_call_origin"]
    node_name = f"{origin_node} → tool_node"
    log_node_stage(node_name, "Started — executing tools")

    message_keys = {
        "submit_job_application": "submit_job_application_messages",
        "is_job_valid": "is_job_valid_messages",
        "extract_job_details": "extract_job_details_messages",
        "resolve_application_url": "resolve_application_url_messages",
        "perform_login": "perform_login_messages",
        "verify_job_status": "verify_job_status_messages",
    }
    message_key = message_keys[origin_node]
    messages = state[message_key]

    last_message = messages[-1]

    tool_calls = last_message.tool_calls
    log_tool_calls(origin_node, tool_calls)

    mcp_client = runtime.context.mcp_client
    if origin_node == "perform_login":
        if len(tool_calls) > 1 and any(call["name"] in {"login", "signup"} for call in tool_calls):
            return {message_key: [
                ToolMessage(content="Call login or signup alone.", tool_call_id=call["id"], name=call["name"])
                for call in tool_calls
            ]}
        tools = get_perform_login_tools(mcp_client)
    elif origin_node == "extract_job_details":
        tools = mcp_client.get_tools(["chrome"])
    else:
        tools = mcp_client.get_tools(["chrome", "gmail"])
    available_tools = {tool.name: tool for tool in tools}
    tool_results = await asyncio.gather(
        *(run_tool_call(tool_call, available_tools) for tool_call in tool_calls)
    )
    return {message_key: [tool_result["data"] if tool_result["success"] else tool_result["error"] for tool_result in tool_results]}

async def run_tool_call(tool_call, available_tools) -> dict:
    tool_name = tool_call["name"]
    tool_args = tool_call["args"].copy()

    # This property is creating a new browser context everytime, which is not what we want
    if tool_name == "new_page":
        tool_args.pop("isolatedContext", None)

    tool = available_tools.get(tool_name)

    if tool is None:
        result = f"Unknown tool requested: {tool_name}"
        logger.warning(result)
    else:
        try:
            result = await await_with_progress(
                f"tool_call {tool_name}",
                "Tool is executing",
                asyncio.wait_for(
                    tool.ainvoke(tool_args),
                    timeout=workflow_settings.tool_timeout_seconds,
                ),
            )
        except asyncio.TimeoutError:
            result = {
                "success": False,
                "error": f"Tool {tool_name} timed out",
            }
            logger.exception("Tool %s timed out", tool_name)

        except Exception as exc:
            result = {
                "success": False,
                "error": f"{type(exc).__name__}: {exc}",
            }
            logger.exception("Tool %s failed", tool_name)

    return {
        "success": True,
        "data": ToolMessage(
            content=result,
            tool_call_id=tool_call["id"],
            name=tool_name,
        ),
    }