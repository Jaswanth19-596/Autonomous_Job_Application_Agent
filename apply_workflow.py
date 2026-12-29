import asyncio
from functools import partial
from uuid import uuid4

from langchain_openai import ChatOpenAI

from config import chrome_settings, database_path, langgraph_checkpoints_path, llm_model_settings, rabbit_mq_settings
from custom_exceptions.exceptions import (
    MessageBrokerConnectionError,
    MessageBrokerConsumingError,
    MessageBrokerError,
)
from db.repositories.database_repository import DatabaseRepository
from db.repositories.job_applications_repository import JobApplicationsRepository
from mcp_connection.chrome_mcp import ChromeMCP
from mcp_connection.gmail_mcp import GmailMCP
from mcp_connection.mcp_client import MCPClient
from mcp_connection.sqlite_mcp import SqliteMCP
from messaging.rabbitmq import RabbitMQPublisher
from utilities.telegram_input import TelegramHumanInput
from workflow.runner import start_workflow
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
import aiosqlite
import socket


async def main():
    telegram = TelegramHumanInput.from_env()
    if telegram is not None:
        await telegram.check_chat()

    client = RabbitMQPublisher(
        connection_url=rabbit_mq_settings.connection_url,
        exchange_name=rabbit_mq_settings.exchange_name,
        queue_names=[rabbit_mq_settings.jobs_queue_name],
    )
    
    langgraph_checkpoints_path.parent.mkdir(parents=True, exist_ok=True)
    conn = await aiosqlite.connect(langgraph_checkpoints_path)
    memory = AsyncSqliteSaver(conn)
    await memory.setup()


    chrome_config = chrome_settings.model_dump()
    # Resolving the ip address from Domain name
    chrome_config["ip_address"] = await asyncio.to_thread(
        socket.gethostbyname, chrome_settings.ip_address
    )
    chrome_mcp_instance = ChromeMCP(**chrome_config)
    gmail_mcp_instance = GmailMCP()
    sqlite_mcp_instance = SqliteMCP(database_path)

    mcp_manager_instance = MCPClient(chrome_mcp_instance, gmail_mcp_instance, sqlite_mcp_instance)
    repo = DatabaseRepository(database_path)
    job_applications_repo = JobApplicationsRepository(database_path)

    thread_id = uuid4()

    model = ChatOpenAI(**llm_model_settings.model_dump())

    handler = partial(
        start_workflow, model=model, mcp_client=mcp_manager_instance, repo=repo,
        job_applications_repo=job_applications_repo, thread_id=thread_id,
        checkpointer=memory, telegram=telegram,
    )

    try:
        await mcp_manager_instance.connect()
        print("Successfully Connected to all the MCP servers")
        await client.connect()
        print("Application Agent Worker connected to the queue : Ready to consume")

        await client.consume(rabbit_mq_settings.jobs_queue_name, handler)

    except MessageBrokerConnectionError as e:
        print(f'Message Broker Connection Exception: {str(e)}')

    except MessageBrokerConsumingError as e:
        print(f'Error while consuming the message: {str(e)}')

    except MessageBrokerError as e:
        print(f'Unknown Exception from Message Broker: {str(e)}')
    except KeyboardInterrupt:
        print('User Stopped the Application')
    finally:
        try:
            await client.close()
        finally:
            await mcp_manager_instance.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
