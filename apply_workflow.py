import asyncio
import signal
import aio_pika
from custom_exceptions.exceptions import MessageBrokerConnectionError, MessageBrokerError, MessageBrokerConsumingError
from workflow.runner import start_workflow
from messaging.rabbitmq import RabbitMQPublisher
from config import rabbit_mq_settings
from mcp_connection.mcp_client import MCPClient
from functools import partial
from db.repositories.database_repository import DatabaseRepository
from db.repositories.job_applications_repository import JobApplicationsRepository
import aiosqlite
from uuid import uuid4
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langchain_openai import ChatOpenAI
import os
from config import llm_model_settings
from mcp_connection.chrome_mcp import ChromeMCP
from mcp_connection.gmail_mcp import GmailMCP
from mcp_connection.sqlite_mcp import SqliteMCP

async def main():
    client = RabbitMQPublisher(
        connection_url=rabbit_mq_settings.connection_url,
        exchange_name=rabbit_mq_settings.exchange_name,
        queue_names=[rabbit_mq_settings.jobs_queue_name],
    )

    chrome_mcp_instance = ChromeMCP(ip_address = '127.0.0.1', port = 18701, user_profile='apply')
    gmail_mcp_instance = GmailMCP()
    sqlite_mcp_instance = SqliteMCP()

    mcp_manager_instance = MCPClient(chrome_mcp_instance, gmail_mcp_instance, sqlite_mcp_instance)
    await mcp_manager_instance.connect()
    
    print("Successfully Connected to MCP")

    repo = DatabaseRepository("jobs.db")
    job_applications_repo = JobApplicationsRepository('jobs.db')


    conn = await aiosqlite.connect("my_database.db")
    checkpointer = AsyncSqliteSaver(
        conn,
        serde=JsonPlusSerializer(
            allowed_msgpack_modules=[("models.sub_schemas", "JobQueryFilter")]
        ),
    )

    thread_id = uuid4()

    model = ChatOpenAI(**llm_model_settings.model_dump())

    handler = partial(start_workflow, model = model, mcp_client = mcp_manager_instance, repo = repo, job_applications_repo = job_applications_repo, checkpointer = checkpointer, thread_id = thread_id)

    try:
        await client.connect()
        print("Application Agent Worker connected to the queue : Ready to consume")

        await client.consume(rabbit_mq_settings.jobs_queue_name, handler)

    except MessageBrokerConnectionError as e:
        print(f'Message Broker Connection Exception: {str(e)}')

    except MessageBrokerConsumingError as e:
        print(f'Error while consuming the message: {str(e)}')

    except MessageBrokerError as e:
        print(f'Unknown Exception from Message Broker: {str(e)}')
    finally:
        try:
            await client.close()
        finally:
            await mcp_manager_instance.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
