import aio_pika
from aio_pika.exceptions import AMQPConnectionError, ChannelInvalidStateError
from custom_exceptions.exceptions import MessageBrokerConnectionError, MessageBrokerError, MessageBrokerPublishingError, MessageBrokerConsumingError
import json


class RabbitMQPublisher:

    def __init__(self, connection_url: str, exchange_name: str, queue_names: list[str]):
        self.connection_url = connection_url
        self.exchange_name = exchange_name
        self.queue_names = queue_names
        self.conn = None
        self.channel = None
        self.exchange = None
        self.queue_mappings = {}

    
    async def connect(self):
        try: 

            self.conn = await aio_pika.connect_robust(self.connection_url)
            self.channel = await self.conn.channel()

            self.exchange = await self.channel.declare_exchange(
                self.exchange_name,
                aio_pika.ExchangeType.FANOUT,
                durable = True
            )

            for queue_name in self.queue_names:
                queue = await self.channel.declare_queue(queue_name, durable = True)
                await queue.bind(self.exchange)
                self.queue_mappings[queue_name] = queue

        except Exception as e:
            raise MessageBrokerConnectionError(f'Failed to connect to Rabbit MQ, check if the rabbit MQ server is running : {e}') from e

    async def publish(self, payload: dict):
        if self.channel is None:
            raise MessageBrokerError("Publisher is not connected")
            
        message = aio_pika.Message(
            body = json.dumps(payload).encode(),
            content_type = "application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT
        )

        try:
            await self.exchange.publish(message, routing_key = "")
        except Exception as e:
            raise MessageBrokerPublishingError(f"Failed to publish the message: {e}") from e
            

    async def consume(self, queue_name, handler):
        queue = self.queue_mappings.get(queue_name)
        
        async with queue.iterator() as messages:
            async for message in messages:
                try:            
                    payload = json.loads(message.body.decode())
                    result = await handler(job_id = payload['job_id'], user_id=payload['user_id'], job_url = payload['job_url'])
                    # result = True
                    if result:                         
                        await message.ack()
                    else:
                        await message.reject(requeue = False)
                except (UnicodeDecodeError, json.JSONDecodeError) as e:
                    await message.reject(requeue = False)
                except (AMQPConnectionError, ChannelInvalidStateError) as e:
                    raise MessageBrokerConsumingError("Consumer connection interrupted") from e
                except Exception as e:
                    raise MessageBrokerConsumingError(f"Failed to consume message: {e}") from e
                    
    async def close(self):
        if self.conn is not None:
            try: 
                await self.conn.close()
            except Exception as e:
                raise MessageBrokerError("Exception while closing the connection")

