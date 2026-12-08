import asyncio
import signal
import aio_pika
from custom_exceptions.exceptions import MessageBrokerConnectionError, MessageBrokerError, MessageBrokerConsumingError
from workflow import start_workflow
from messaging.rabbitmq import RabbitMQPublisher
from config import rabbit_mq_settings
from mcp_connection.mcp_manager import MCPManager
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

async def main():
    client = RabbitMQPublisher(
        connection_url=rabbit_mq_settings.connection_url,
        exchange_name=rabbit_mq_settings.exchange_name,
        queue_names=[rabbit_mq_settings.jobs_queue_name],
    )
    mcp_manager_instance = MCPManager()
    await mcp_manager_instance.start()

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

    # model = ChatOpenAI(
    #     model="muse-spark-1.3-contributor",
    #     api_key=os.getenv("OPENCODE_API_KEY"),
    #     base_url="https://opencode.ai/zen/go/v1",
    #     default_headers={"User-Agent": "jobapplicationagent/0.1.0"},
    #     use_responses_api=True,
    #     timeout=120.0,
    #     max_retries=2,
    #     temperature = 0
    # )
    model = ChatOpenAI(**llm_model_settings.model_dump())

    handler = partial(start_workflow, model = model,mcp_manager = mcp_manager_instance, repo = repo, job_applications_repo = job_applications_repo, checkpointer = checkpointer, thread_id = thread_id)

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
            await mcp_manager_instance.stop()


if __name__ == "__main__":
    asyncio.run(main())
