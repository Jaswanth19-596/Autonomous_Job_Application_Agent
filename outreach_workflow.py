import asyncio
import json
from pathlib import Path
from typing import TypedDict, Annotated
from langchain_openai import ChatOpenAI
from langgraph.graph import MessagesState
from langchain_core.messages import AnyMessage, HumanMessage, SystemMessage, ToolMessage
from prompts import load_prompt
from langgraph.graph.message import add_messages
from langgraph.graph import END, START, StateGraph
from langchain_core.tools import tool
from config import llm_model_settings
import os
from dotenv import load_dotenv
from typing import Literal
from mcp_connection.mcp_client import MCPClient
from mcp_connection.chrome_mcp import ChromeMCP
from mcp_connection.gmail_mcp import GmailMCP
from langchain_core.runnables import RunnableConfig
from utilities.contexts import OutreachWorkflowContext
from utilities.custom_tools import get_resume, save_contact, get_contacts, get_job_details
from langgraph.runtime import Runtime
from utilities.opencode import bind_model_and_tools
from utilities.application_logging import setup_application_logging
from workflow_observability import log_node_execution
from pydantic import BaseModel
from messaging.rabbitmq import RabbitMQPublisher
from config import outreach_chrome_settings, rabbit_mq_settings
from custom_exceptions.exceptions import MessageBrokerError, MessageBrokerConsumingError, MessageBrokerConnectionError
from utilities.contexts import OutreachWorkflowContext
from functools import partial
from config import llm_model_settings
from langchain_openai import ChatOpenAI
load_dotenv()

class OutreachState(BaseModel):
    extract_information_messages : Annotated[list[AnyMessage], add_messages]
    reach_out_messages: Annotated[list[AnyMessage], add_messages]
    tool_call_origin: Literal['reach_out', 'extract_information'] = 'extract_information'
    tool_call: bool = False
    next_node: Literal['reach_out', 'extract_information', "END"] = 'extract_information'



async def run_tool_call(tool_call, tools_by_name):

    tool_name = tool_call['name']
    tool_args = tool_call['args']
    tool_id = tool_call['id']

    tool = tools_by_name.get(tool_name)

    tool_response = await tool.ainvoke(tool_args)

    return ToolMessage(
        content = tool_response,
        tool_call_id = tool_id,
        name = tool_name
    )



@log_node_execution
async def tool_node(state: OutreachState, runtime: Runtime[OutreachWorkflowContext]):
    tool_call_origin = state.tool_call_origin

    mapping = {
        'extract_information': 'extract_information_messages',
        'reach_out': 'reach_out_messages'
    }

    messages_list_name = mapping.get(tool_call_origin)
    response = getattr(state, messages_list_name)[-1]

    tool_calls = response.tool_calls

    if response.text.strip():
        print(response.text, flush = True)

    print("Tool calls: ")
    for tool_call in tool_calls:
        print(f"Tool Call: {tool_call['name']}")

    tool_responses = await asyncio.gather(*[run_tool_call(tool_call, runtime.context.tools_by_name) for tool_call in tool_calls])

    if tool_call_origin == 'extract_information':
        return {
            'extract_information_messages': tool_responses,
            'tool_call': False
        }
    if tool_call_origin == 'reach_out':
        return {
            'reach_out_messages': tool_responses,
            'tool_call': False
        }
    


async def route_after_tool(state: OutreachState):
    if state.tool_call_origin == 'extract_information':
        return 'extract_information'
    if state.tool_call_origin == 'reach_out':
        return 'reach_out'

from pydantic import BaseModel
from typing import Literal

class TaskResult(BaseModel):
    status: Literal["in_progress", "completed", "blocked"]
    reason: str


@log_node_execution
async def extract_information(state: OutreachState, config: RunnableConfig, runtime: Runtime[OutreachWorkflowContext]):

    tools = [
        *runtime.context.mcp_client.get_tools(['chrome']),
        save_contact,
        get_contacts
    ]
    model = runtime.context.model

    model = model.with_structured_output(
        TaskResult,
        tools = tools,
        method = 'json_schema',
        strict = True,
        include_raw=True,
        extra_headers = {"x-opencode-session": config['configurable']['thread_id']}
    )

    result = await model.ainvoke(state.extract_information_messages)

    response = result["raw"]

    print(response.text)

    if response.tool_calls:
        return {
            'tool_call': True,
            'extract_information_messages': response,
            'tool_call_origin': 'extract_information'
        }

    if result["parsed"]:
        if result['parsed'].status == "completed":
            return {
                'extract_information_messages': response,
                "next_node": "reach_out",
                "tool_call": False
            }
        elif result['parsed'].status == "in_progress":
            return {
                "extract_information_messages": response,
                "next_node": "extract_information",
                "tool_call": False
            }

    return {
        'extract_information_messages': response,
        'tool_call': False,
        'next_node': 'extract_information'
    }

@log_node_execution
async def reach_out(state:OutreachState, runtime: Runtime[OutreachWorkflowContext], config: RunnableConfig):
    model = runtime.context.model
    tools = [
        *runtime.context.mcp_client.get_tools(['gmail']),
        get_contacts, get_job_details, get_resume
    ]

    model = model.with_structured_output(
        schema = TaskResult,
        method =  "json_schema",
        include_raw = True,
        strict = True,
        tools = tools,
        extra_headers = {"x-opencode-session": config['configurable']['thread_id']}
    )

    result = await model.ainvoke(state.reach_out_messages)

    response = result["raw"]

    if response.tool_calls:
        return {
            'tool_call': True,
            'reach_out_messages': response,
            'tool_call_origin': 'reach_out'
        }

    if result["parsed"]:
        print(f"In the parsed phase {result['parsed'].status}")
        if result['parsed'].status == "completed":
            return {
                'reach_out_messages': response,
                "next_node": "END",
                "tool_call": False
            }
        elif result['parsed'].status == "in_progress":
            return {
                "reach_out_messages": response,
                "next_node": "reach_out",
                "tool_call": False
            }

    if result["parsing_error"] is not None:
        raise result["parsing_error"]


    raise ValueError(
        "Model returned neither tool calls nor valid task status."
    )

def extract_information_condition(state: OutreachState):
    if state.tool_call:
        return 'tool_node'
    
    return state.next_node

def reach_out_condition(state: OutreachState):
    if state.tool_call:
        return 'tool_node'
    return END if state.next_node == "END" else state.next_node
    


graph = StateGraph(OutreachState)
graph.add_node(extract_information)
graph.add_node(reach_out)
graph.add_node(tool_node)
graph.add_edge(START, 'extract_information')
graph.add_conditional_edges('extract_information', extract_information_condition)
graph.add_conditional_edges('reach_out', reach_out_condition)
graph.add_conditional_edges('tool_node', route_after_tool, {
    'reach_out': 'reach_out',
    'extract_information': 'extract_information'
})


workflow = graph.compile()


async def start_workflow(model: ChatOpenAI, mcp_client: MCPClient, tools_by_name: dict, job_id: int, user_id: int, job_url: str = "") -> OutreachState:
    """Load fresh agent prompts and run outreach for the supplied request."""
    setup_application_logging()
    extraction_messages = [SystemMessage(content=load_prompt(
        "jobright_outreach/extract_information/system.txt"
    ))]
    outreach_messages = [SystemMessage(content=load_prompt(
        "jobright_outreach/reach_out/system.txt"
    ))]
    if job_url.strip():
        extraction_messages.append(HumanMessage(content=job_url))
        outreach_messages.append(HumanMessage(content=job_url))

    outreach_context = OutreachWorkflowContext(mcp_client, model, tools_by_name)

    thread_id = f'{job_id}:{job_url}'

    try:
        async with mcp_client.chrome_mcp.chrome.job_tabs():
            return await workflow.ainvoke({
                'extract_information_messages': extraction_messages,
                'reach_out_messages': outreach_messages
                }, config = {"configurable": {"job_id": job_id, "user_id": user_id, 'thread_id': thread_id}},
                context = outreach_context
            )
    except Exception as e:
        print(f"Exception while executing the workflow : {str(e)}")
        raise


async def main() -> None:
    client = RabbitMQPublisher(rabbit_mq_settings.connection_url, rabbit_mq_settings.exchange_name, [rabbit_mq_settings.reach_out_queue_name])

    chrome_mcp_instance = ChromeMCP(**outreach_chrome_settings.model_dump())
    mcp_client = MCPClient(chrome_mcp_instance, GmailMCP())

    try:
        await mcp_client.connect()
        tools = [
            *mcp_client.get_tools(['gmail', 'chrome']),
            get_resume, save_contact, get_contacts, get_job_details
        ]
        tools_by_name = {tool.name: tool for tool in tools}
        model = ChatOpenAI(**llm_model_settings.model_dump())
        handler = partial(start_workflow, model=model, mcp_client=mcp_client, tools_by_name=tools_by_name)

        await client.connect()
        print("Outreach Agent Worker connected to the queue")

        await client.consume(rabbit_mq_settings.reach_out_queue_name, handler)

    except MessageBrokerConnectionError as e:
        print(f"Cannot connect to Message Broker : {str(e)}")
    except MessageBrokerConsumingError as e:
        print(f"Cannot consume data from Message Broker : {str(e)}")
    except MessageBrokerError as e:
        print(f"Unknowne exception from Message Broker : {str(e)}")
    finally:
        try:
            await client.close()
        finally:
            await mcp_client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
