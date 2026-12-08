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
from mcp_connection.mcp_manager import MCPManager
from langchain_core.runnables import RunnableConfig
from db.repositories.job_contacts_repository import ContactInput, JobContactsRepository
load_dotenv()

class OutreachState(MessagesState):
    extract_information_messages : Annotated[list[AnyMessage], add_messages]
    reach_out_messages: Annotated[list[AnyMessage], add_messages]
    tool_call_origin: Literal['reach_out', 'extract_information']
    tool_call: bool



@tool
async def save_contacts(contact: ContactInput, config: RunnableConfig):
    """
        Saves recruiter and employee contacts found during the job search to
        the jobs database. Use it after you find contact details that you want
        to keep. Send many contacts in one call (up to 50), not one call per
        contact.

        Do not use it to check if a contact is already saved. This tool does not
        search or return saved contacts. If a contact with the same email or
        LinkedIn URL already exists, it is updated and not added again.

        Returns a short message with the number of contacts saved. If saving
        fails, returns an error message that says what to fix.
    """
    repo = JobContactsRepository('jobs.db')
    context = config['configurable']

    total_changes = await repo.save_contact(context['job_id'], contact, user_id = context['user_id'])

    return f"Saved {total_changes} contact(s) to the jobs database."

@tool
async def get_contacts(config: RunnableConfig) -> str:
    """Retrieve saved contacts for the current application."""
    context = config["configurable"]
    job_id = context["job_id"]
    user_id = context["user_id"]

    repo = JobContactsRepository('jobs.db')

    contacts = await repo.list_contacts(job_id, user_id=user_id)

    return str(contacts)

@tool
async def get_job_details(config: RunnableConfig) -> str:
    """Wait for and retrieve the current application's saved job description and details."""
    context = config["configurable"]
    job_id = context["job_id"]

    repo = JobContactsRepository("jobs.db")

    try:
        job_details = await repo.get_job_details(job_id, user_id=context["user_id"])
    except (TimeoutError, ValueError) as error:
        return str(error)
    return json.dumps(job_details, ensure_ascii=False)


@tool
def get_resume() -> str:
    """Retrieve the candidate resume text used by the application workflow."""
    try:
        resume = (Path(__file__).resolve().parent / "user/resume.txt").read_text(encoding="utf-8")
    except OSError:
        return "Resume unavailable."
    return resume.strip() or "Resume unavailable."


tools_by_name = {}
mcp_manager = MCPManager()


async def run_tool_call(tool_call):
    global tools_by_name
    # print(tools_by_name)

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



async def tool_node(state: OutreachState):
    tool_call_origin = state['tool_call_origin']

    mapping = {
        'extract_information': 'extract_information_messages',
        'reach_out': 'reach_out_messages'
    }

    messages_list_name = mapping.get(tool_call_origin)
    response = state.get(messages_list_name)[-1]

    tool_calls = response.tool_calls

    if response.text.strip():
        print(response.text, flush = True)

    tool_responses: list[ToolMessage] = []

    for tool_call in tool_calls:
        tool_response = await run_tool_call(tool_call)
        print(f"Tool Call: {tool_call['name']}")

        tool_responses.append(tool_response)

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
    if state['tool_call_origin'] == 'extract_information':
        return 'extract_information'
    if state['tool_call_origin'] == 'reach_out':
        return 'reach_out'



async def get_model_with_tools(mcp_servers):
    global tools_by_name
    tools = await mcp_manager.start(mcp_servers)

    if 'save_contacts' in mcp_servers:
        tools.append(save_contacts)

    if 'get_contacts' in mcp_servers:
        tools.append(get_contacts)

    if 'get_job_details' in mcp_servers:
        tools.append(get_job_details)

    if 'get_resume' in mcp_servers:
        tools.append(get_resume)

    tools_by_name = {f'{tool.name}': tool for tool in tools}
    model = ChatOpenAI(**(llm_model_settings.model_dump()))

    return model.bind_tools(tools = tools)



async def extract_information(state: OutreachState):

    model = await get_model_with_tools(['chrome', 'save_contacts'])

    response = await model.ainvoke(state['extract_information_messages'])

    if response.tool_calls:
        return {
            'tool_call': True,
            'extract_information_messages': response,
            'tool_call_origin': 'extract_information'
        }

    return {
        'extract_information_messages': response,
        'tool_call': False,
    }

async def reach_out(state:OutreachState):

    model = await get_model_with_tools(['get_contacts', 'get_job_details', 'get_resume', 'gmail'])

    response = await model.ainvoke(state['reach_out_messages'])

    if response.tool_calls:
        return {
            'reach_out_messages': response,
            'tool_call_origin': 'reach_out',
            'tool_call': True
        }

    return {
        'reach_out_messages': response
    }



graph = StateGraph(OutreachState)
graph.add_node(extract_information)
graph.add_node(reach_out)
graph.add_node(tool_node)
graph.add_edge(START, 'extract_information')
graph.add_conditional_edges('tool_node', route_after_tool, {
    'reach_out': 'reach_out',
    'extract_information': 'extract_information'
})

graph.add_conditional_edges('extract_information', lambda x : 'tool_node' if x['tool_call'] else 'reach_out')
graph.add_conditional_edges('reach_out', lambda x : 'tool_node' if x['tool_call'] else END)


workflow = graph.compile()


async def start_workflow(job_id: int, user_id: int, job_url: str = "") -> OutreachState:
    """Load fresh agent prompts and run outreach for the supplied request."""
    extraction_messages = [SystemMessage(content=load_prompt(
        "jobright_outreach/extract_information/system.txt"
    ))]
    outreach_messages = [SystemMessage(content=load_prompt(
        "jobright_outreach/reach_out/system.txt"
    ))]
    if job_url.strip():
        extraction_messages.append(HumanMessage(content=job_url))
        outreach_messages.append(HumanMessage(content=job_url))
    try:
        return await workflow.ainvoke({
            'extract_information_messages': extraction_messages,
            'reach_out_messages': outreach_messages
            }, config = {"configurable": {"job_id": job_id, "user_id": user_id}}
        )
    finally:
        tools_by_name.clear()
        await mcp_manager.stop()


from messaging.rabbitmq import RabbitMQPublisher
from config import rabbit_mq_settings
from custom_exceptions.exceptions import MessageBrokerError, MessageBrokerConsumingError, MessageBrokerConnectionError

async def main() -> None:
    client = RabbitMQPublisher(rabbit_mq_settings.connection_url, rabbit_mq_settings.exchange_name, [rabbit_mq_settings.reach_out_queue_name])


    try:
        await client.connect()
        print("Outreach Agent Worker connected to the queue")

        await client.consume(rabbit_mq_settings.reach_out_queue_name, start_workflow)

    except MessageBrokerConnectionError as e:
        print(f"Cannot connect to Message Broker : {str(e)}")
    except MessageBrokerConsumingError as e:
        print(f"Cannot consume data from Message Broker : {str(e)}")
    except MessageBrokerError as e:
        print(f"Unknowne exception from Message Broker : {str(e)}")


if __name__ == "__main__":
    asyncio.run(main())
