import asyncio, json
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage, ToolMessage
from prompts import load_prompt
from workflow_nodes.node_shared import (
    application_answer_source,
    get_custom_model_with_tools,
    get_custom_structured_model,
)
from utilities.custom_tools import add_to_job_queue, ban_company, unban_company, update_user_name, get_banned_companies, get_job_status, get_job_events, create_jobright_tool

import os
from dotenv import load_dotenv
from mcp_connection.mcp_manager import MCPManager
from utilities.opencode import OPENCODE_USER_AGENT, opencode_session_headers
from langchain_openai import ChatOpenAI
from db.repositories.database_repository import DatabaseRepository
from config import filters, search_url
from service_layer.jobright_service import JobRightService

load_dotenv()

TOOL_TIMEOUT=10
MAX_STEPS = 8
class ChatAgent:

    def __init__(self, model, tools, system_prompt):
        self.model = model.bind_tools(tools)
        self.tools = {t.name: t for t in tools}
        self.system = SystemMessage(content = system_prompt)
        self.history: list[BaseMessage] = [self.system]


    async def _run_tool(self, tool_call: dict) -> ToolMessage:
        print(f"Executing tool: {tool_call['name']}")
        name, args, cid = tool_call["name"], tool_call["args"], tool_call["id"]

        def make_tool_msg(content, status = "success"):
            return ToolMessage(content = content, tool_call_id = cid, name = name, status = status)

        tool = self.tools.get(name)

        if tool is None:
            return make_tool_msg(f'Unknown tool {name}: error')

        try:
            result = await asyncio.wait_for(tool.ainvoke(args), 10)
            text = result if isinstance(result, str) else json.dumps(result, default = str)
            return make_tool_msg(text)

        except Exception as e:
            return make_tool_msg(f'{type(e).__name__}: {e}: error')

        
    async def turn(self, user_text: str)-> str:
        msgs = [*self.history, HumanMessage(content = user_text)]

        for _ in range(MAX_STEPS):
            ai = await self.model.ainvoke([self.system, *msgs])
            msgs.append(ai)

            if not ai.tool_calls:
                self.history = msgs
                return ai.content if isinstance(ai.content, str) else str(ai.content[1]['text'])
            
            results = await asyncio.gather(*(self._run_tool(tool_call) for tool_call in ai.tool_calls))
            msgs.extend(results)

        self.history = msgs
        return "I hit my tool-step limit. Please narrow the request"



async def main():

    db = DatabaseRepository('jobs.db')

    user_profile = await db.get_user_profile(1)

    SYSTEM_PROMPT = f"""
        You are an assistant that helps users with the job applications. You have been given access to multiple different tools. 
        When the user provides a job URL, your job is to use the custom tool to add_to_job_queue tool So that the job is added to the queue and a worker can apply for it. 

        Use the tools to perform the necessary work. 
        
        User Details: {user_profile['name'], user_profile['banned_companies']}

    """



    
    jobright_service = JobRightService(search_url, filters)
    get_jobright_jobs = create_jobright_tool(jobright_service)



    mcp_manager = MCPManager()
    mcp_tools = await mcp_manager.start(['sqlite'])
    tools = [*mcp_tools, add_to_job_queue, ban_company, unban_company, update_user_name, get_banned_companies, get_job_status, get_job_events, get_jobright_jobs]


    headers = {"x-opencode-session": "111"}
    model = ChatOpenAI(
        model="muse-spark-1.3-contributor",
        api_key=os.getenv("OPENCODE_API_KEY"),
        base_url="https://opencode.ai/zen/go/v1",
        default_headers=headers,
        use_responses_api=True,
        timeout=120.0,
        max_retries=2,
        temperature = 0
    )
    agent = ChatAgent(model, tools, SYSTEM_PROMPT)

    while True:
        text = await asyncio.to_thread(input, "you> ")
        print(await agent.turn(text))


if __name__ == "__main__":
    asyncio.run(main())
