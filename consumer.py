import asyncio
import signal
import aio_pika
from workflow import start_workflow
from workflow_nodes.node_shared import shutdown_mcp_tools

async def main():
    loop = asyncio.get_running_loop()
    worker = asyncio.current_task()
    stopping = False

    def request_stop():
        nonlocal stopping
        if not stopping:
            stopping = True
            worker.cancel()

    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, request_stop)

    conn = None
    try:
        conn = await aio_pika.connect_robust("amqp://guest:guest@localhost/")
        channel = await conn.channel()
        queue = await channel.declare_queue("jobs", durable=True)

        async with queue.iterator() as it:
            async for message in it:
                job_url = message.body.decode()
                print("Job Url: ", job_url)
                await start_workflow(job_url=job_url)
                await message.ack()
                # break
    finally:
        try:
            await shutdown_mcp_tools()
        finally:
            try:
                if conn is not None:
                    await conn.close()
            finally:
                for sig in (signal.SIGINT, signal.SIGTERM):
                    loop.remove_signal_handler(sig)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass

