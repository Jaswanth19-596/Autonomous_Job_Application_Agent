import aio_pika

class RabbitMQPublisher:

    def __init__(self, queue_url, queue_name):
        self.queue_url = queue_url
        self.queue_name = queue_name
        self.conn = None
        self.channel = None

    
    async def connect(self):
        # conn = await aio_pika.connect_robust("amqp://guest:guest@localhost/")
        self.conn = await aio_pika.connect_robust(self.queue_url)
        self.channel = await self.conn.channel()

        # await channel.declare_queue("jobs", durable = True)
        await self.channel.declare_queue(self.queue_name, durable = True)

    async def publish(self, url):
        if self.channel is None:
            raise RuntimeError("Publisher is not connected")
            
        message = aio_pika.Message(body = str(url).encode())
        await self.channel.default_exchange.publish(message, routing_key = self.queue_name)

    async def close(self):
        if self.conn is not None:
            await self.conn.close()

