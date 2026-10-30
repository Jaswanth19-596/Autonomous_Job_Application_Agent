
from langchain.tools import tool
from pydantic import BaseModel, Field, HttpUrl, field_validator, model_validator
import asyncio, aio_pika
from utilities.jobright import get_jobright_jobs
from utilities.database_repository import DatabaseRepository



class AddToJobQueueInput(BaseModel):
    """Input schema for adding job postings to the application queue."""

    job_urls: list[HttpUrl] = Field(
        ...,
        min_length=1,
        description=(
            "A list of direct URLs to individual job postings "
            "that should be added to the job application queue. "
            "Each URL must point to a specific job listing, not a "
            "job search results page, company homepage, or general "
            "careers page. Multiple job URLs can be submitted "
            "in a single tool call."
        ),
    )

    @field_validator("job_urls")
    @classmethod
    def remove_duplicates(cls, urls):
        return list(dict.fromkeys(urls))


@tool(args_schema=AddToJobQueueInput)
async def add_to_job_queue(job_urls: list[str]) -> dict:
    """
    Add job posting URLs to the job application queue for later processing.

    Use this tool when you discover one or more relevant job openings
    that match the candidate's job search preferences and eligibility
    requirements, and those jobs should be queued for application.

    When to use:
    - After identifying suitable job postings during a job search.
    - When the user explicitly requests adding jobs to the queue.
    - When collecting multiple relevant job opportunities for
      subsequent automated application processing.

    Instructions:
    - Only provide direct links to individual job postings.
    - Include multiple URLs in one call when possible.
    - Do not include search result pages or company homepages.
    - Do not invent or guess job posting URLs.
    - Avoid submitting duplicate URLs.
    - Do not assume that adding a job means applying to it.
    - Use a separate application tool to submit applications.

    This tool only queues jobs. It does not submit applications,
    verify application eligibility, or guarantee that a job
    posting is still active.

    Returns:
        A structured result indicating which job URLs were
        successfully queued.
    """
    # Replace with actual queue persistence logic.
    repo = DatabaseRepository('jobs.db')
    queued_urls = [str(url) for url in job_urls if not await repo.check_if_already_applied(str(url), str(url))]


    conn = await aio_pika.connect_robust("amqp://guest:guest@localhost/")
    channel = await conn.channel()

    await channel.declare_queue("jobs", durable = True)

    for url in job_urls:
        await channel.default_exchange.publish(aio_pika.Message(body = str(url).encode()), routing_key = "jobs")
        print(f"Added {url} to the queue")

    await conn.close()

    return {
        "status": "success",
        "queued_count": len(queued_urls),
        "queued_urls": queued_urls,
        "message": "Job URLs received for queue processing."
    }


from utilities.database_repository import DatabaseRepository

MAX_EVENTS = 25


class JobIdArgs(BaseModel):
    job_id: int | None = Field(
        None, gt=0, description="Numeric job application ID; provide this or job_url",
    )
    job_url: str | None = Field(
        None, description="Original posting or application URL; uses the newest matching job",
    )

    @field_validator("job_url")
    @classmethod
    def validate_job_url(cls, value):
        if value is None:
            return value
        value = value.strip()
        HttpUrl(value)
        return value

    @model_validator(mode="after")
    def require_one_identifier(self):
        if (self.job_id is None) == (self.job_url is None):
            raise ValueError("Provide exactly one of job_id or job_url")
        return self


class JobEventsArgs(JobIdArgs):
    limit: int = Field(10, ge=1, le=MAX_EVENTS, description="Number of events to return")
    before_id: int | None = Field(
        None, gt=0,
        description="Pagination cursor: return events older than this event ID",
    )


@tool(args_schema=JobIdArgs)
async def get_job_status(job_id: int | None = None, job_url: str | None = None) -> dict:
    """Get a bounded summary of a job's current progress.

    Provide either job_id or job_url. URLs select the newest matching application.
    Prefer this tool for status questions. Returns the latest event, overall
    state, saved application_status and reason, repeated stages collapsed into
    counts, total events and elapsed seconds. 'completed' alone does not mean
    applied; inspect application_status. 'rejected' means skipped/not applied by
    the agent, not an employer rejection.
    Stages indicate visits, not confirmed completion. No raw event history.
    """
    repo = DatabaseRepository("jobs.db")
    requested = JobIdArgs(job_id=job_id, job_url=job_url)
    job_id = await repo.resolve_job_id(requested.job_id, requested.job_url)
    if job_id is None:
        return {"job_id": requested.job_id, "job_url": requested.job_url,
                "error": "Job application not found"}
    summary = await repo.get_job_summary(job_id)
    if summary is None:
        return {"job_id": job_id, "error": "Job application not found"}
    return summary


@tool(args_schema=JobEventsArgs)
async def get_job_events(
    job_id: int | None = None, limit: int = 10, before_id: int | None = None,
    job_url: str | None = None,
) -> dict:
    """Inspect a small page of job events to investigate failures or past stages.

    Provide either job_id or job_url. URLs select the newest matching application.
    Use the returned job_id for subsequent pages to keep pagination on the same run.
    Events are newest first, with at most 25 per call. Pass next_before_id as
    before_id to request older events. An empty page ends pagination.
    Prefer get_job_status for ordinary progress questions.
    """
    repo = DatabaseRepository("jobs.db")
    requested = JobEventsArgs(job_id=job_id, job_url=job_url, limit=limit, before_id=before_id)
    job_id = await repo.resolve_job_id(requested.job_id, requested.job_url)
    if job_id is None:
        return {"job_id": requested.job_id, "job_url": requested.job_url,
                "error": "Job application not found"}
    events = await repo.get_job_events(job_id, limit, before_id)
    return {
        "job_id": job_id,
        "events": events,
        "next_before_id": events[-1]["id"] if len(events) == limit else None,
    }
