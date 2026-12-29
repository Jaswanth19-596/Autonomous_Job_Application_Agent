import aio_pika
from aio_pika.exceptions import AMQPConnectionError, ChannelInvalidStateError
from custom_exceptions.exceptions import MessageBrokerConnectionError, MessageBrokerError, MessageBrokerPublishingError, MessageBrokerConsumingError
import json
import asyncio
from config import rabbit_mq_settings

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
        retry_limit = rabbit_mq_settings.retry_limit
        for attempt in range(retry_limit):
            try: 
                self.conn = await aio_pika.connect_robust(self.connection_url, timeout=10)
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

                return

            except (AMQPConnectionError, ConnectionRefusedError, ConnectionResetError, TimeoutError) as e: 
                if attempt == retry_limit - 1:
                    raise MessageBrokerConnectionError(f'Failed to connect to Rabbit MQ, check if the rabbit MQ server is running : {e}') from e
                
                delay = min(2 ** attempt, 30)
                await asyncio.sleep(delay)
            
            except Exception as e:
                raise MessageBrokerConnectionError(f'Failed to connect to Rabbit MQ : {e}') from e
                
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

        if queue is None:
            raise MessageBrokerConsumingError(
                f"Queue {queue_name} does not exist"
            )
        
        try:
            async with queue.iterator() as messages:
                async for message in messages:
                    # 1. Validate the incoming message
                    try:            
                        payload = json.loads(message.body.decode())
                        job_id = payload["job_id"]
                        user_id = payload["user_id"]
                        job_url = payload["job_url"]

                    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as e:
                        await message.reject(requeue=False)
                        continue
                    
                    try:
                        result = await handler(job_id=job_id, user_id=user_id, job_url=job_url)
                    except Exception as e:
                        raise MessageBrokerConsumingError(
                            f"Workflow execution failed: {e}"
                        ) from e
                        
                        if result:                         
                            await message.ack()
                        else:
                            await message.reject(requeue = False)

        except (AMQPConnectionError, ConnectionError, ChannelInvalidStateError, TimeoutError,) as e:
            raise MessageBrokerConsumingError(
                f"Consumer connection interrupted: {e}"
            ) from e
                
        except Exception as e:
            raise MessageBrokerConsumingError(f"Failed to consume message: {e}") from e
                    
    async def close(self):
        if self.conn is not None:
            try: 
                await self.conn.close()
            except Exception as e:
                raise MessageBrokerError("Exception while closing the connection")

