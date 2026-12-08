import asyncio
from pydantic import BaseModel, Field

import aiosqlite


class ContactInput(BaseModel):
    employee_name: str = Field(
        min_length=1,
        description="Full name of the person, e.g. 'Priya Sharma'.",
    )
    role: str | None = Field(
        default=None,
        description="Job title, e.g. 'Engineering Manager'. Omit if unknown.",
    )
    email: str | None = Field(
        default=None,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
        description="Work email address. Omit if unknown. Never guess an email.",
    )
    linkedin_url: str | None = Field(
        default=None,
        pattern=r"^https://([a-z]{2,3}\.)?linkedin\.com/in/[\w\-%]+/?$",
        description=(
            "Full profile URL, e.g. 'https://www.linkedin.com/in/priya-sharma'. "
            "Omit if unknown."
        ),
    )


class JobContactsRepository:
    def __init__(self, db_path: str):
        self.db_path = db_path

    async def save_contact(
        self, job_id: int, contact: ContactInput, *, user_id: int
    ) -> int:
        """Save one contact and return 1 if it was inserted, 0 if it already existed."""
        name = contact.employee_name.strip()
        if not name:
            raise ValueError("employee_name must contain a name")

        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute("PRAGMA foreign_keys = ON")
            await conn.execute("BEGIN IMMEDIATE")
            async with conn.execute(
                "SELECT 1 FROM job_applications WHERE id = ? AND user_id = ?",
                (job_id, user_id),
            ) as cursor:
                if await cursor.fetchone() is None:
                    raise ValueError("Job application not found for this user")

            # IS also matches two NULL values when an extraction is retried.
            cursor = await conn.execute(
                """
                INSERT INTO job_application_contacts
                    (job_id, employee_name, role, email, linkedin_url)
                SELECT ?1, ?2, ?3, ?4, ?5
                WHERE NOT EXISTS (
                    SELECT 1 FROM job_application_contacts
                    WHERE job_id = ?1 AND employee_name = ?2
                    AND role IS ?3 AND email IS ?4 AND linkedin_url IS ?5
                )
                """,
                (job_id, name, contact.role, contact.email, contact.linkedin_url),
            )
            inserted = cursor.rowcount
            await conn.commit()
            return inserted

    async def list_contacts(self, job_id: int, *, user_id: int) -> list[dict]:
        """Return contacts for an application owned by the user, ordered by ID."""
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute(
                """
                SELECT c.contact_id, c.job_id, c.employee_name, c.role,
                       c.email, c.linkedin_url
                FROM job_application_contacts AS c
                JOIN job_applications AS j ON j.id = c.job_id
                WHERE c.job_id = ? AND j.user_id = ?
                ORDER BY c.contact_id
                """,
                (job_id, user_id),
            ) as cursor:
                return [dict(row) for row in await cursor.fetchall()]

    async def get_job_details(
        self, job_id: int, *, user_id: int, timeout_seconds: float = 60
    ) -> dict:
        """Wait for the application worker to save a nonblank job description."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_seconds
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            while True:
                async with conn.execute(
                    """
                    SELECT id AS job_id, url, title, company_name, location, apply_url,
                           salary, description, employment_level, employment_type, jobboard
                    FROM job_applications WHERE id = ? AND user_id = ?
                    """,
                    (job_id, user_id),
                ) as cursor:
                    row = await cursor.fetchone()

                if row is None:
                    raise ValueError("Job application not found for this user")
                if (row["description"] or "").strip():
                    return dict(row)

                remaining = deadline - loop.time()
                if remaining <= 0:
                    raise TimeoutError(f"Job {job_id} still has no saved description.")
                await asyncio.sleep(min(2, remaining))
