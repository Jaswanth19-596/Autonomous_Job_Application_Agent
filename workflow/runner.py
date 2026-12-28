import asyncio
from websockets.client import backoff
from collections import deque
import os
from dotenv import load_dotenv
from utilities.application_logging import setup_application_logging
import traceback

from langgraph.graph import StateGraph, START, END

from typing import Any
from config import chat_settings
from prompts import load_prompt
from utilities.notifications import notify_human_input
from utilities.terminal_progress import timed_human_input
from utilities.telegram_input import TelegramHumanInput



from langgraph.types import Command

from langgraph.types import RetryPolicy
from langchain_core.exceptions import OutputParserException
from langchain_openai.chat_models.base import OpenAIRateLimitError
from langchain_core.messages import SystemMessage
from utilities.contexts import AppContext

from workflow.my_state import MyState
from db.repositories.job_applications_repository import JobApplicationsRepository
from db.repositories.database_repository import DatabaseRepository
from workflow.graph import build_graph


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



async def start_workflow(
    job_id: int, user_id: int, job_url: str, model, mcp_client, repo,
    job_applications_repo, thread_id, checkpointer,
    *, telegram: TelegramHumanInput | None = None,
) -> bool:
    """Run the graph from the command line.

    User data is loaded automatically by the initialize_user_data node,
    so we only need to provide the system prompt message.
    """
    session_id= f"{job_id}:{thread_id}"

    context = AppContext(repo, job_applications_repo, mcp_client, model, user_id)

    graph = build_graph()

    workflow = graph.compile(checkpointer=checkpointer)

    config = {
        "configurable": {
            "thread_id": session_id
        }
    }

    try:
        async with mcp_client.chrome_mcp.chrome.job_tabs():
            result = await workflow.ainvoke({'job_url': job_url, 'job_id': job_id}, config, context=context)

            while result.get("__interrupt__"):
                interrupt_data = result["__interrupt__"][0].value
                prompt = interrupt_data["prompt"]
                timeout_seconds = interrupt_data.get("timeout_seconds")
                if telegram is not None and user_id == chat_settings.user_id:
                    user_input = await telegram.request_reply(prompt, job_id, timeout_seconds)
                else:
                    await asyncio.to_thread(notify_human_input, prompt)
                    if timeout_seconds:
                        user_input = await timed_human_input(prompt, timeout_seconds)
                    else:
                        user_input = await asyncio.to_thread(input, prompt)
                result = await workflow.ainvoke(Command(resume=user_input), config, context = context)

        return True

    except Exception as e:
        print(f"Exception while running the workflow : {str(e)}")
        traceback.print_exc()
        raise
    finally:
        return False
    
        








