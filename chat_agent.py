import asyncio, json
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, ToolMessage
from prompts import load_prompt
from utilities.custom_tools import create_add_to_job_queue_tool, create_jobright_tool, get_resume, create_database_tools

import os
from dotenv import load_dotenv
from mcp_connection.mcp_client import MCPClient
from utilities.opencode import opencode_session_headers
from langchain_openai import ChatOpenAI
from db.repositories.database_repository import DatabaseRepository
from db.repositories.job_contacts_repository import JobContactsRepository
from db.repositories.job_applications_repository import JobApplicationsRepository
from service_layer.job_queue_service import JobQueueService
from messaging.rabbitmq import RabbitMQPublisher
from config import chat_settings, database_settings, filters, search_url, workflow_settings
from service_layer.jobright_service import JobRightService
from config import llm_model_settings, rabbit_mq_settings
from mcp_connection.chrome_mcp import ChromeMCP
from mcp_connection.sqlite_mcp import SqliteMCP
from langchain_core.runnables import RunnableConfig
load_dotenv()

class ChatAgent:

    def __init__(self, model, tools, system_prompt, config: RunnableConfig):
        self.model = model.bind_tools(tools)
        self.tools = {t.name: t for t in tools}
        self.system = SystemMessage(content = system_prompt)
        self.history: list[BaseMessage] = [self.system]
        self.config = config


    async def _run_tool(self, tool_call: dict) -> ToolMessage:
        print(f"Executing tool: {tool_call['name']}")
        name, args, cid = tool_call["name"], tool_call["args"], tool_call["id"]

        def make_tool_msg(content, status = "success"):
            return ToolMessage(content = content, tool_call_id = cid, name = name, status = status)

        tool = self.tools.get(name)

        if tool is None:
            return make_tool_msg(f'Unknown tool {name}: error')

        try:
            result = await asyncio.wait_for(tool.ainvoke(args, config = self.config), timeout=chat_settings.tool_timeout_seconds)
            text = result if isinstance(result, str) else json.dumps(result, default = str)
            return make_tool_msg(text)

        except Exception as e:
            return make_tool_msg(f'{type(e).__name__}: {e}: error')

        
    async def turn(self, user_text: str)-> str:
        msgs = [*self.history, HumanMessage(content = user_text)]

        for _ in range(chat_settings.max_steps):
            ai = await self.model.ainvoke([self.system, *msgs])
            msgs.append(ai)

            if not ai.tool_calls:
                self.history = msgs
                return ai.text
            
            results = await asyncio.gather(*(self._run_tool(tool_call) for tool_call in ai.tool_calls))
            msgs.extend(results)

        self.history = msgs
        return "I hit my tool-step limit. Please narrow the request"


def create_agent_system_prompt(user_profile):
    return f"""
        You are an assistant that helps users with the job applications. You have been given access to multiple different tools. 
        When the user provides a job URL, your job is to use the custom tool to add_to_job_queue tool So that the job is added to the queue and a worker can apply for it. 

        Use the tools to perform the necessary work. 
        
        User Details: {user_profile['name'], user_profile['banned_companies']}
    """



async def main():

    db_repo = DatabaseRepository(database_settings.database_path)
    jobs_repo = JobContactsRepository(database_settings.database_path)

    publisher = RabbitMQPublisher(rabbit_mq_settings.connection_url, rabbit_mq_settings.exchange_name, [rabbit_mq_settings.jobs_queue_name, rabbit_mq_settings.reach_out_queue_name])
    repo = JobApplicationsRepository(database_settings.database_path)

    job_queue_service = JobQueueService(publisher, repo)
    jobright_service = JobRightService(search_url, filters, timeout_seconds=workflow_settings.jobright_timeout_seconds)


    user_profile = await db_repo.get_user_profile(chat_settings.user_id)

    SYSTEM_PROMPT = create_agent_system_prompt(user_profile)
    
    get_jobright_jobs = create_jobright_tool(jobright_service)
    add_to_job_queue = create_add_to_job_queue_tool(job_queue_service)
    database_tools = create_database_tools(db_repo, jobs_repo)

    sqlite_mcp_instance = SqliteMCP()
    mcp_client = MCPClient(sqlite_mcp=sqlite_mcp_instance)
    await mcp_client.connect()

    mcp_tools = mcp_client.get_tools(['sqlite'])
    tools = [*mcp_tools, *database_tools, get_jobright_jobs, add_to_job_queue, get_resume]

    config: RunnableConfig = {
        "configurable": {
            "user_id": chat_settings.user_id
        }
    }

    model = ChatOpenAI(**llm_model_settings.model_dump())
    agent = ChatAgent(model, tools, SYSTEM_PROMPT, config)

    while True:
        text = await asyncio.to_thread(input, "you> ")
        print(await agent.turn(text))


if __name__ == "__main__":
    asyncio.run(main())
