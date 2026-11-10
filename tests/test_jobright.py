import copy
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from langchain_core.tools import ToolException
from pydantic import ValidationError

from utilities import jobright


def listing(job_id="job-123", **overrides):
    job = {
        "jobId": job_id,
        "jobTitle": "Junior AI Engineer",
        "jobSeniority": "Entry Level",
        "jobLocation": "New York, NY",
        "employmentType": "Full-time",
        "salaryDesc": "$90K/yr - $120K/yr",
        "applyLink": f"https://example.com/apply/{job_id}",
        "jobSummary": "Build AI applications.",
        "coreResponsibilities": ["Develop agents."],
        "skillSummaries": ["Python"],
        "countryCode": "US",
        "isDeleted": False,
        "isCitizenOnly": False,
        "isClearanceRequired": False,
        "displayScore": 99,
        "publishTime": "2026-10-30 01:00:00",
    }
    job.update(overrides)
    return {
        "jobResult": job,
        "companyResult": {"companyName": "Example", "companyId": "private-company-id"},
        "jobNotes": {"allFeatures": {"u_resume_name": "private-profile-data"}},
    }


class JobrightRecordsTests(unittest.TestCase):
    def test_records_fit_real_database_schema_and_preserve_defaults(self):
        records = jobright.jobright_records([listing()])
        with tempfile.TemporaryDirectory() as directory:
            with sqlite3.connect(Path(directory) / "jobs.db") as conn:
                conn.executescript((jobright.PROJECT_ROOT / "db/schema.sql").read_text())
                columns = {row[1] for row in conn.execute("PRAGMA table_info(job_applications)")}
                database_owned = {"id", "status", "reason", "created_at", "updated_at", "current_node"}
                record = records[0]
                self.assertEqual(set(record), columns - database_owned)
                self.assertTrue(all(value is None or isinstance(value, str) for value in record.values()))
                conn.execute(
                    f"INSERT INTO job_applications ({', '.join(record)}) VALUES ({', '.join('?' for _ in record)})",
                    list(record.values()),
                )
                saved = conn.execute("SELECT id, status, created_at, company_name, salary FROM job_applications").fetchone()
                self.assertEqual(saved[:2], (1, "pending"))
                self.assertTrue(saved[2])
                self.assertEqual(saved[3:], ("Example", "$90K/yr - $120K/yr"))
        self.assertEqual(records[0]["url"], "https://jobright.ai/jobs/info/job-123")
        self.assertEqual(records[0]["apply_url"], "https://example.com/apply/job-123")
        self.assertEqual(records[0]["description"], "Build AI applications.")
        self.assertNotIn("private-profile-data", json.dumps(records))

    def test_closed_and_ineligible_listings_are_excluded(self):
        excluded = [
            {"isDeleted": True},
            {"isCitizenOnly": True},
            {"isClearanceRequired": True},
            {"countryCode": "CA"},
        ]
        entries = [listing(str(index), **fields) for index, fields in enumerate(excluded)]
        entries += [listing("accepted")]
        self.assertEqual(len(jobright.jobright_records(entries)), 1)

    def test_mapping_preserves_api_seniority_without_keyword_checks(self):
        entries = [
            listing("mixed", jobSeniority="Entry, Mid, Senior Level, Lead/Staff"),
            listing("missing", jobTitle="AI Engineer", jobSeniority=None),
        ]
        records = jobright.jobright_records(entries)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["employment_level"], entries[0]["jobResult"]["jobSeniority"])
        self.assertIsNone(records[1]["employment_level"])

    def test_missing_fields_stay_null_and_application_url_is_validated(self):
        entry = listing(jobLocation=None, salaryDesc=None, applyLink="javascript:alert(1)")
        entry["companyResult"] = None
        record = jobright.jobright_records([entry])[0]
        for field in ("company_name", "location", "salary", "apply_url"):
            self.assertIsNone(record[field])
        fallback = listing(job_id=None, applyLink="invalid", originalUrl="https://example.com/job")
        self.assertEqual(jobright.jobright_records([fallback])[0]["url"], "https://example.com/job")
        fallback["jobResult"]["originalUrl"] = "file:///tmp/not-a-job"
        self.assertEqual(jobright.jobright_records([fallback]), [])

    def test_duplicate_postings_and_application_links_are_removed_without_mutation(self):
        entry = listing()
        same_application = listing("other", applyLink=entry["jobResult"]["applyLink"])
        entries = [entry, copy.deepcopy(entry), same_application, None, {"jobResult": None}]
        original = copy.deepcopy(entries)
        self.assertEqual(len(jobright.jobright_records(entries)), 1)
        self.assertEqual(entries, original)


class JobrightToolTests(unittest.IsolatedAsyncioTestCase):
    async def call_tool(self, handler, args=None):
        client_class = httpx.AsyncClient
        transport = httpx.MockTransport(handler)
        with patch.dict(os.environ, {"JOBRIGHT_COOKIE": "session-secret"}), \
             patch.object(jobright, "load_dotenv"), \
             patch.object(Path, "write_text", side_effect=AssertionError("Search must not write files")), \
             patch.object(jobright.httpx, "AsyncClient", side_effect=lambda **kw: client_class(transport=transport, **kw)):
            return await jobright.get_jobright_jobs.ainvoke(args or {})

    async def test_registered_tool_sends_filters_and_paginates_before_cleaning(self):
        def handler(request):
            self.assertEqual(request.method, "POST")
            self.assertEqual(str(request.url).split("?")[0], jobright.SEARCH_URL)
            self.assertEqual(request.headers["cookie"], "SESSION_ID=session-secret")
            self.assertEqual(dict(request.url.params), {
                "searchType": "job_title", "refresh": "false", "count": "20", "position": "40", "sortCondition": "0",
            })
            filters = json.loads(request.content)
            self.assertEqual(filters["seniority"], [2])
            self.assertEqual(filters["daysAgo"], 1)
            self.assertEqual(filters["annualSalaryMinimum"], 60000)
            self.assertEqual(filters["workModel"], [1, 2, 3])
            self.assertEqual(filters["jobTypes"], [1])
            self.assertEqual(filters["country"], "US")
            self.assertTrue(filters["excludeSecurityClearance"])
            self.assertTrue(filters["excludeUsCitizen"])
            self.assertEqual(
                [item["title"] for item in filters["jobTaxonomyList"]],
                ["AI Engineer", "ML Engineer", "Software Engineer", "Agentic AI Engineer", "Data Scientist"],
            )
            return httpx.Response(200, json={"success": True, "result": {"jobList": [listing(jobTitle="AI Engineer")]}})

        result = await self.call_tool(handler, {"count": 20, "position": 40})
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["title"], "AI Engineer")

    async def test_authentication_errors_do_not_expose_response_or_cookie(self):
        responses = [
            httpx.Response(401, text="session-secret"),
            httpx.Response(403, text="session-secret"),
            httpx.Response(200, json={"success": False, "errorCode": 41001, "errorMsg": "session-secret"}),
        ]
        for response in responses:
            with self.subTest(status=response.status_code):
                with self.assertRaises(ToolException) as error:
                    await self.call_tool(lambda request: response)
                self.assertIn("session", str(error.exception).lower())
                self.assertNotIn("session-secret", str(error.exception))

    async def test_empty_search_and_invalid_responses(self):
        result = await self.call_tool(lambda request: httpx.Response(200, json={"success": True, "result": {"jobList": []}}))
        self.assertEqual(result, [])
        for response in [
            httpx.Response(200, text="<html>Login</html>"),
            httpx.Response(200, json={"success": True, "result": {}}),
            httpx.Response(200, json=[]),
            httpx.Response(500, text="server details"),
            httpx.Response(302, headers={"Location": "https://example.com/login"}),
        ]:
            with self.subTest(status=response.status_code):
                with self.assertRaises(ToolException):
                    await self.call_tool(lambda request: response)

    async def test_network_timeout_is_actionable(self):
        def handler(request):
            raise httpx.ReadTimeout("session-secret", request=request)
        with self.assertRaisesRegex(ToolException, "timed out"):
            await self.call_tool(handler)

    async def test_tool_rejects_invalid_page_arguments(self):
        for args in ({"count": 0}, {"count": 51}, {"position": -1}):
            with self.subTest(args=args):
                with self.assertRaises(ValidationError):
                    await jobright.get_jobright_jobs.ainvoke(args)


class JobrightCookieTests(unittest.TestCase):
    def test_raw_session_and_full_cookie_header_are_supported(self):
        for value, expected in [
            ("session-secret", "SESSION_ID=session-secret"),
            ("SESSION_ID=session-secret", "SESSION_ID=session-secret"),
            ("Cookie: other=1; SESSION_ID=session-secret", "other=1; SESSION_ID=session-secret"),
        ]:
            with patch.dict(os.environ, {"JOBRIGHT_COOKIE": value}), patch.object(jobright, "load_dotenv"):
                self.assertEqual(jobright._session_cookie(), expected)

    def test_missing_and_truncated_cookies_fail_locally(self):
        for value in ("", "SESSION_ID=", "other=1", "secret…", "secret...", "SESSION_ID=x\nother=1"):
            with self.subTest(value=value):
                with patch.dict(os.environ, {"JOBRIGHT_COOKIE": value}), patch.object(jobright, "load_dotenv"):
                    with self.assertRaises(ToolException):
                        jobright._session_cookie()


if __name__ == "__main__":
    unittest.main()
