from websockets.client import backoff
from collections import deque
import os
from dotenv import load_dotenv
from utilities.application_logging import setup_application_logging


from langgraph.graph import StateGraph, START, END
from nodes import (
    extract_job_details,
    initialize_user_data,
    resolve_application_url,
    perform_login,
    submit_job_application,
    update_job_status,
    is_job_valid,
    tool_node,
    verify_job_status,
    shutdown_mcp_tools,
    human_in_the_loop,
    customize_resume
)
from typing import Any
from prompts import load_prompt
from utilities.terminal_progress import timed_human_input
from utilities.routing import (
    submit_application_decision,
    route_after_validation,
    route_after_resolving_url,
    route_after_login,
    route_after_verification
)
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
import aiosqlite
from langgraph.types import Command
from uuid import uuid4
from langgraph.types import RetryPolicy
from langchain_core.exceptions import OutputParserException
from langchain_openai.chat_models.base import OpenAIRateLimitError
from workflow_state import MyState
from workflow_nodes.node_shared import close_application_browser
from langchain_core.messages import SystemMessage

load_dotenv()
# Agent addressing and project naming are mutually exclusive in LangSmith.
if not any(os.getenv(name) for name in (
    "LANGSMITH_PROJECT",
    "LANGCHAIN_PROJECT",
    "LANGSMITH_AGENT_ID",
    "LANGSMITH_AGENT_ENVIRONMENT",
)):
    os.environ["LANGSMITH_PROJECT"] = "JobApplicationAgent"
setup_application_logging()

graph = StateGraph(MyState)

retry_policy = RetryPolicy(
    initial_interval=0.5,
    backoff_factor = 2.0,
    max_interval = 64,
    max_attempts = 3,
    jitter = True,
    retry_on = [OpenAIRateLimitError, OutputParserException]
)







graph.add_node(initialize_user_data, retry_policy=retry_policy)
graph.add_node(extract_job_details, retry_policy=retry_policy)
graph.add_node(is_job_valid, retry_policy=retry_policy)
graph.add_node(resolve_application_url, retry_policy=retry_policy)
graph.add_node(perform_login, retry_policy=retry_policy)
graph.add_node(submit_job_application, retry_policy=retry_policy)
graph.add_node(update_job_status, retry_policy=retry_policy)
graph.add_node(verify_job_status, retry_policy=retry_policy)
graph.add_node("tool_node", tool_node, retry_policy=retry_policy)
graph.add_node(human_in_the_loop, retry_policy=retry_policy)
graph.add_node(customize_resume, retry_policy=retry_policy)
graph.add_node(close_application_browser)


graph.add_edge(START, "initialize_user_data")
graph.add_edge("initialize_user_data", "is_job_valid")

graph.add_conditional_edges(
    "perform_login",
    route_after_login
)
graph.add_conditional_edges(
    "is_job_valid",
    route_after_validation
)

graph.add_edge("extract_job_details", "customize_resume")
graph.add_edge("customize_resume" , "resolve_application_url")
graph.add_conditional_edges(
    "resolve_application_url",
    route_after_resolving_url
)
graph.add_edge("update_job_status", "close_application_browser")
graph.add_edge("close_application_browser", END)


graph.add_conditional_edges(
    "submit_job_application",
    submit_application_decision
)

graph.add_conditional_edges(    
    "verify_job_status",
    route_after_verification
)

graph.add_conditional_edges(
    "tool_node",
    lambda state: state["tool_call_origin"],
    {
        "is_job_valid": "is_job_valid",
        "resolve_application_url": "resolve_application_url",
        "perform_login": "perform_login",
        "submit_job_application": "submit_job_application",
        "verify_job_status": "verify_job_status",
    },
)

graph.add_conditional_edges("human_in_the_loop", lambda state: state.get("human_intervention_origin") or "update_job_status", {
    "submit_job_application": "submit_job_application",
    "resolve_application_url": "resolve_application_url",
    "perform_login": "perform_login",
    "update_job_status": "update_job_status",
})


from utilities.contexts import AppContext
from db.repositories.job_applications_repository import JobApplicationsRepository


async def start_workflow(job_url: str):
    """Run the graph from the command line.

    User data is loaded automatically by the initialize_user_data node,
    so we only need to provide the system prompt message.
    """

    repo = DatabaseRepository("jobs.db")
    context = AppContext(repo)

    job_id = await repo.insert({'url': job_url})

    conn = await aiosqlite.connect("my_database.db")
    checkpointer = AsyncSqliteSaver(
        conn,
        serde=JsonPlusSerializer(
            allowed_msgpack_modules=[("models.sub_schemas", "JobQueryFilter")]
        ),
    )
    workflow = graph.compile(
        checkpointer=checkpointer
    )

    config = {
        "configurable": {
            "thread_id": f"{job_id}:{uuid4()}"
        }
    }

    try:
        result = await workflow.ainvoke({'job_url': job_url, 'job_id': job_id}, config, context=context)

        while result.get("__interrupt__"):
            interrupt_data = result["__interrupt__"][0].value
            if interrupt_data.get("timeout_seconds"):
                user_input = await timed_human_input(
                    interrupt_data["prompt"], interrupt_data["timeout_seconds"],
                )
            else:
                user_input = input(interrupt_data["prompt"])
            result = await workflow.ainvoke(Command(resume=user_input), config, context = context)
    finally:
        await shutdown_mcp_tools()
        await conn.close()








