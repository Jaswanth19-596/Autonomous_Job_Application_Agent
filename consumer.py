import asyncio
import aio_pika
from workflow import start_workflow

async def main():

    conn = await aio_pika.connect_robust("amqp://guest:guest@localhost/")
    channel = await conn.channel()
    queue = await channel.declare_queue("jobs", durable = True)


    async with queue.iterator() as it:
        async for message in it:
            job_url = message.body.decode()
            print("Job Url: ", job_url)

            await start_workflow(job_url=job_url)

            await message.ack()


asyncio.run(main())

