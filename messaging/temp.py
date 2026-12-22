import asyncio
from messaging.rabbitmq import RabbitMQPublisher
from config import rabbit_mq_settings

async def main():
    server = RabbitMQPublisher(rabbit_mq_settings.connection_url, rabbit_mq_settings.exchange_name, ['hello'])
    await server.connect()

    print("Connected to the queue successfully")

    await server.publish({'name': "Jaswanth"})
    await server.publish({'name': "KHS"})
    await server.publish({'name': "KCR"})



asyncio.run(main())