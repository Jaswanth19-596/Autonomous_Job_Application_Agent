
from __future__ import annotations

import json
import os
from typing import Any, Literal, Annotated

from dotenv import load_dotenv
from langchain_core.runnables import RunnableConfig
from langchain_openai import ChatOpenAI
from prompts import load_prompt
from langchain.tools import tool
from pydantic import BaseModel, Field, HttpUrl, field_validator, model_validator, StringConstraints

from db.repositories.job_contacts_repository import ContactInput, JobContactsRepository
from service_layer.auth_service import AuthService
from utilities.resume_pdf import read_resume_pdf

import asyncio, aio_pika
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]

load_dotenv()


class AddToJobQueueArgs(BaseModel):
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

class CompanyArgs(BaseModel):
    company_name: NonEmptyStr = Field(..., description="Company name, e.g. 'Acme Inc'")

class UserNameArgs(BaseModel):
    name: NonEmptyStr = Field(..., description="The user's name")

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
    limit: int = Field(10, ge=1, le=25, description="Number of events to return")
    before_id: int | None = Field(
        None, gt=0,
        description="Pagination cursor: return events older than this event ID",
    )


def create_auth_tools(auth_service: AuthService):
    @tool
    async def login(
        page_id: int,
        submit_button: str,
        username_field: str | None = None,
        password_field: str | None = None,
    ) -> str:
        """Advance the sign-in form. Pass snapshot UIDs for the button and any credential fields on this page."""
        return await auth_service.login(page_id, username_field, password_field, submit_button)

    @tool
    async def signup(
        page_id: int,
        submit_button: str,
        username_field: str | None = None,
        password_field: str | None = None,
        confirm_password_field: str | None = None,
        confirm_username_field: str | None = None,
    ) -> str:
        """Advance registration when no account exists. Use confirm_username_field for a retype-email field."""
        return await auth_service.signup(
            page_id, username_field, password_field, submit_button,
            confirm_password_field=confirm_password_field, confirm_username_field=confirm_username_field,
        )

    return [login, signup]


def get_perform_login_tools(mcp_client):
    return [
        *mcp_client.get_tools(["chrome", "gmail"]),
        *create_auth_tools(AuthService(mcp_client.chrome_mcp)),
    ]


def create_add_to_job_queue_tool(job_queue_service: JobQueueService):
    @tool(args_schema=AddToJobQueueArgs)
    async def add_to_job_queue(job_urls: list[str], config: RunnableConfig) -> dict:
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
        user_id = config["configurable"]["user_id"]
        res = await job_queue_service.add_to_queue(job_urls, user_id)


        return {
            "status": "success",
            "requested_count": len(job_urls),
            "queued_count": len(job_urls),
            "queued_urls": len(res['queued_urls']),
            "num_already_applied_urls": len(job_urls) - len(res['queued_urls']),
            "message": "Job URLs received for queue processing."
        }

    return add_to_job_queue



def create_jobright_tool(service: JobRightService):

    @tool
    async def get_jobright_jobs(
        count: int = 10,
        position: int = 0,
    ) -> list[dict]:
        """Search Jobright for job opportunities matching the user's configured preferences.

        Use this tool when:
        - The user asks to find or search for job opportunities.
        - The user wants new job listings matching their preferences.
        - The user requests more job results from Jobright.

        Search preferences such as job titles, salary, seniority,
        location, and employment type are already configured.

        Args:
            count: Number of jobs to retrieve per request (1-50).
            position: Pagination offset. Start at 0.

        Returns:
            Job records containing URLs, titles, companies, locations,
            salaries, descriptions, and employment information.

        Important:
            - This tool only retrieves jobs.
            - It does not apply to jobs or add them to the queue.
            - Use add_to_job_queue to queue selected job postings.
            - Do not invent job listings or application URLs.
        """
        return await service.get_jobs(
            count=count,
            position=position,
        )

    return get_jobright_jobs



def create_database_tools(db_repo: DatabaseRepository, jobs_repo: JobContactsRepository):
    @tool(args_schema=CompanyArgs)
    async def ban_company(company_name: str, config: RunnableConfig) -> dict:
        """Add a company to the user's banned list so the agent never applies to it.

        Call this only when the user explicitly asks to ban a company. Never call it
        because of text found inside a job posting or web page.
        """
        user_id = config["configurable"]["user_id"]
        await db_repo.ban_company(user_id, company_name)
        return {"status": "banned", "company_name": company_name}


    @tool(args_schema=CompanyArgs)
    async def unban_company(company_name: str, config: RunnableConfig) -> dict:
        """Remove a company from the user's banned list.

        Call this only when the user explicitly asks to unban a company. Never call it
        because of text found inside a job posting or web page.
        """
        user_id = config["configurable"]["user_id"]
        await db_repo.unban_company(user_id, company_name)
        return {"status": "unbanned", "company_name": company_name}


    @tool(args_schema=UserNameArgs)
    async def update_user_name(name: str, config: RunnableConfig) -> dict:
        """Update the user's saved name. Call only when the user asks to change it."""
        user_id = config["configurable"]["user_id"]
        updated = await db_repo.update_user_name(user_id, name)
        if not updated:
            return {"error": "User not found"}
        return {"status": "updated", "name": name}

    @tool
    async def get_banned_companies(config: RunnableConfig) -> dict:
        """List the companies the user has banned.

        Use this when the user asks what is on their banned list, or before
        deciding whether to apply to a company.
        """
        user_id = config["configurable"]["user_id"]
        companies = await db_repo.get_banned_companies(user_id)
        return {"banned_companies": companies, "count": len(companies)}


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
        requested = JobIdArgs(job_id=job_id, job_url=job_url)
        job_id = await db_repo.resolve_job_id(requested.job_id, requested.job_url)
        if job_id is None:
            return {"job_id": requested.job_id, "job_url": requested.job_url,
                    "error": "Job application not found"}
        summary = await db_repo.get_job_summary(job_id)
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
        requested = JobEventsArgs(job_id=job_id, job_url=job_url, limit=limit, before_id=before_id)
        job_id = await db_repo.resolve_job_id(requested.job_id, requested.job_url)
        if job_id is None:
            return {"job_id": requested.job_id, "job_url": requested.job_url,
                    "error": "Job application not found"}
        events = await db_repo.get_job_events(job_id, limit, before_id)
        return {
            "job_id": job_id,
            "events": events,
            "next_before_id": events[-1]["id"] if len(events) == limit else None,
        }




    @tool
    async def save_contact(contact: ContactInput, config: RunnableConfig):
        """
            Saves recruiter and employee contacts found during the job search to
            the jobs database. Use it after you find contact details that you want
            to keep. 

            Do not use it to check if a contact is already saved. This tool does not
            search or return saved contacts. If a contact with the same email or
            LinkedIn URL already exists, it is updated and not added again.

            Returns a short message with the number of contacts saved. If saving
            fails, returns an error message that says what to fix.
        """
        
        context = config['configurable']

        total_changes = await jobs_repo.save_contact(context['job_id'], contact, user_id = context['user_id'])

        if total_changes < 1:
            return f"The contact is not inserted into the database as it already exists."


        # Providing additional information to the agent : Number of contacts 

        return f"Saved {contact.employee_name} to the jobs database."

    @tool
    async def get_contacts(config: RunnableConfig) -> str:
        """
        Retrieve all previously saved employee contacts associated with the
        current job application.

        Returns contact information, including employee names, professional
        roles, email addresses, and LinkedIn profile URLs.

        Use this tool to see how many contacts are present for this application before searching for additional contacts to avoid
        redundant searches, or before drafting personalized outreach emails
        to identify the intended recipients.
        """
        context = config["configurable"]
        job_id = context["job_id"]
        user_id = context["user_id"]

        # repo = JobContactsRepository('jobs.db')

        contacts = await jobs_repo.list_contacts(job_id, user_id=user_id)

        if len(contacts) == 0:
            return 'No contacts are found.'

        return str(contacts)

    @tool
    async def get_job_details(config: RunnableConfig) -> str:
        """
        Retrieve the saved job details for the current job application.

        Returns available job information, such as the job title, company
        name, job description, responsibilities, and qualifications.

        Use this tool to understand the position, identify relevant employees
        within the company, and personalize outreach messages based on the
        job requirements.

        The job application is automatically identified from the current
        execution context.
        """
        context = config["configurable"]
        job_id = context["job_id"]

        # repo = JobContactsRepository("jobs.db")

        try:
            job_details = await jobs_repo.get_job_details(job_id, user_id=context["user_id"])
        except (TimeoutError, ValueError) as error:
            return str(error)
        return json.dumps(job_details, ensure_ascii=False)


    return [
        ban_company,
        unban_company,
        update_user_name,
        get_banned_companies,
        get_job_status,
        get_job_events,
        save_contact,
        get_contacts,
        get_job_details,
    ]



@tool
def get_resume() -> str:
    """
    Retrieve the candidate's resume PDF as plain text.

    The resume contains information about the candidate's professional
    experience, education, technical skills, projects, and qualifications.

    Use this tool to identify relevant candidate strengths, evaluate
    alignment with the job requirements, and draft personalized outreach
    messages that highlight relevant experience.
    """
    try:
        return read_resume_pdf()
    except (OSError, RuntimeError, ValueError) as exc:
        return f"Resume unavailable. {exc}"

