import aio_pika
from db.repositories.job_applications_repository import JobApplicationsRepository
# from messaging.rabbitmq import RabbitMQPublisher

class JobQueueService:

    def __init__(self, publisher, repo):
        self.publisher = publisher
        self.repo = repo
        

    async def add_to_queue(self, job_urls: list[str]):

        queued_urls = [str(url) for url in job_urls if not await self.repo.check_if_already_applied(str(url), str(url))]

        await self.publisher.connect()

        for url in queued_urls:
            await self.publisher.publish(url)

            print(f"Added {url} to the queue")

        await self.publisher.close()

        return {
            'queued_urls': queued_urls,
        }


    