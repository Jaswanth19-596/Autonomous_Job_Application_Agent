"""Jobright search tool. Returns database fields directly to the agent."""

import asyncio
import os
import re
from pathlib import Path
from typing import Annotated
from urllib.parse import quote, urlsplit

import httpx
from dotenv import load_dotenv
from langchain_core.tools import ToolException, tool
from pydantic import Field

# PROJECT_ROOT = Path(__file__).resolve().parents[1]

# FILTERS = {
#     "jobTaxonomyList": [
#         {"taxonomyId": "00-00-00", "title": "AI Engineer"},
#         {"taxonomyId": "00-00-00", "title": "ML Engineer"},
#         {"taxonomyId": "00-00-00", "title": "Software Engineer"},
#         {"taxonomyId": "00-00-00", "title": "Agentic AI Engineer"},
#         {"taxonomyId": "00-00-00", "title": "Data Scientist"},
#     ],
#     "country": "US",
#     "workModel": [1, 2, 3],
#     "jobTypes": [1],
#     "seniority": [2],
#     "daysAgo": 1,
#     "annualSalaryMinimum": 60000,
#     "excludeSecurityClearance": True,
#     "excludeUsCitizen": True,
# }

load_dotenv()

class JobRightService:

    def __init__(self, search_url, filters, *, timeout_seconds: float = 30):
        self.search_url = search_url
        self.filters = filters
        self.timeout_seconds = timeout_seconds


    def _get_session_cookie(self):
        
        self.cookie = os.environ['JOBRIGHT_COOKIE']

        if "=" not in self.cookie:
            self.cookie = f"SESSION_ID={self.cookie}"

        return self.cookie


    async def get_jobs(self,
        count: Annotated[int, Field(ge=1, le=50)] = 10,
        position: Annotated[int, Field(ge=0)] = 0,
    ) -> list[dict]:
        """Search AI/ML jobs with Jobright's entry-level filter and return database fields.

        Returns only database listing fields, including url and apply_url. Does not
        write files or queue jobs. Seniority is filtered by the API, not by local keywords.
        count is the API page size; increment position by count for the next page.
        """
        params = {
            "searchType": "job_title", "refresh": "true" if position == 0 else "false",
            "count": count, "position": position, "sortCondition": 0,
        }
        cookie = self._get_session_cookie()

        try:
            async with asyncio.timeout(self.timeout_seconds), httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(
                    self.search_url, params=params, json=self.filters,
                    headers={"Cookie": cookie, "Accept": "application/json"},
                )
        except (TimeoutError, httpx.TimeoutException):
            raise ToolException("Jobright search timed out. Try again.") from None
        except httpx.RequestError:
            raise ToolException("Could not connect to Jobright.") from None
        if response.status_code in {401, 403}:
            raise ToolException("Jobright rejected the session. Refresh JOBRIGHT_COOKIE.")
        if not response.is_success:
            raise ToolException(f"Jobright returned HTTP {response.status_code}.")
        try:
            payload = response.json()
        except ValueError:
            raise ToolException("Jobright returned a non-JSON response.") from None
        if not isinstance(payload, dict) or payload.get("success") is not True:
            raise ToolException("Jobright search failed. Check your session and try again.")
        result = payload.get("result")
        if not isinstance(result, dict) or not isinstance(result.get("jobList"), list):
            raise ToolException("Jobright returned an unexpected response without a job list.")


        return self.jobright_records(result["jobList"])

    @staticmethod
    def _text(value) -> str | None:
        return (value.strip() or None) if isinstance(value, str) else None

    @staticmethod
    def _http_url(value) -> str | None:
        value = JobRightService._text(value)
        try:
            url = urlsplit(value or "")
            if url.scheme in {"http", "https"} and url.hostname and not url.username and not url.password:
                return value
        except ValueError:
            pass
        return None


    def jobright_records(self, entries: list) -> list[dict]:
        records, seen = [], set()
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("jobResult"), dict):
                continue
            job = entry["jobResult"]
            if any(job.get(key) is True for key in (
                "isDeleted", "isCitizenOnly", "isClearanceRequired",
            )):
                continue
            if (job.get("countryCode") or "US").upper() != "US":
                continue
            apply_url = JobRightService._http_url(job.get("applyLink")) or JobRightService._http_url(job.get("originalUrl"))
            job_id = JobRightService._text(job.get("jobId"))
            url = f"https://jobright.ai/jobs/info/{quote(job_id, safe='')}" if job_id else apply_url
            if not url or url in seen or (apply_url and apply_url in seen):
                continue
            company = entry.get("companyResult") or {}
            records.append({
                "url": url,
                "title": JobRightService._text(job.get("jobTitle")),
                "company_name": JobRightService._text(company.get("companyName")),
                "location": JobRightService._text(job.get("jobLocation")),
                "apply_url": apply_url,
                "salary": JobRightService._text(job.get("salaryDesc")),
                "description": JobRightService._text(job.get("jobSummary")),
                "employment_level": JobRightService._text(job.get("jobSeniority")),
                "employment_type": JobRightService._text(job.get("employmentType")),
                "jobboard": "Jobright",
            })
            seen.update((url, apply_url))
        return records


