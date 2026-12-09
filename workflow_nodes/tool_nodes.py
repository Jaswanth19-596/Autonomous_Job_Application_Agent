


"""Execute tool calls requested by workflow nodes."""

import asyncio
import logging

from langchain_core.messages import ToolMessage
from langgraph.runtime import Runtime

from utilities.contexts import AppContext
from utilities.custom_tools import generate_application_answer
from utilities.terminal_progress import log_node_stage, log_tool_calls
from workflow_observability import append_run_event, await_with_progress, log_node_execution


logger = logging.getLogger(__name__)
tools_by_name = {generate_application_answer.name: generate_application_answer}


@log_node_execution
async def tool_node(state, runtime: Runtime[AppContext]):
    await append_run_event(state, runtime, "tool_node", "Executing tools for the current application stage.")
    origin_node = state.get("tool_call_origin", "unknown_node")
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
    message_key = message_keys.get(origin_node, "messages")
    messages = state[message_key]

    last_message = messages[-1]

    tool_calls = last_message.tool_calls
    log_tool_calls(origin_node, tool_calls)

    mcp_manager = runtime.context.mcp_manager
    if origin_node == "extract_job_details":
        available_tools = {tool.name: tool for tool in mcp_manager.get_tools(["chrome"])}
    else:
        mcp_tools = mcp_manager.get_tools(["chrome", "gmail"])
        available_tools = {**tools_by_name, **{tool.name: tool for tool in mcp_tools}}
    tool_messages = await asyncio.gather(
        *(run_tool_call(tool_call, available_tools) for tool_call in tool_calls)
    )
    return {message_key: tool_messages}


async def run_tool_call(tool_call, available_tools):
    tool_name = tool_call["name"]
    tool = available_tools.get(tool_name)

    if tool is None:
        result = f"Unknown tool requested: {tool_name}"
        logger.warning(result)
    else:
        try:
            result = await await_with_progress(
                f"tool_call {tool_name}",
                "Tool is executing",
                tool.ainvoke(tool_call["args"]),
            )
        except asyncio.TimeoutError:
            result = {"error": f"Tool {tool_name} timed out after 60 seconds"}
            logger.exception("Tool %s timed out", tool_name)
        except Exception as exc:
            result = {"error": f"{type(exc).__name__}: {exc}"}
            logger.exception("Tool %s failed", tool_name)

    return ToolMessage(content=result, tool_call_id=tool_call["id"], name=tool_name)
