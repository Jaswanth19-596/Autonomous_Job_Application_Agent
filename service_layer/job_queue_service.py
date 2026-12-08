import aio_pika
from db.repositories.job_applications_repository import JobApplicationsRepository

class JobQueueService:

    def __init__(self, publisher, repo):
        self.publisher = publisher
        self.repo = repo
        

    async def add_to_queue(self, job_urls: list[str], user_id):

        queued_urls = [str(url) for url in job_urls if not await self.repo.check_if_already_applied(str(url), str(url), user_id)]

        await self.publisher.connect()

        for job_url in queued_urls:
            job_applications_repo = JobApplicationsRepository("jobs.db")
            job_id = await job_applications_repo.insert({'url': job_url, 'user_id': user_id})

            await self.publisher.publish({'job_id': job_id, 'job_url': job_url, 'user_id': user_id})

            print(f"Added {job_url} to the queue")

        await self.publisher.close()

        return {
            'queued_urls': queued_urls,
        }


    