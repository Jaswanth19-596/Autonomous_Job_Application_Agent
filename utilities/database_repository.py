
import asyncio
import aiosqlite

# Only application data may be updated; identity and timestamps are DB-managed.
_UPDATABLE_COLUMNS = frozenset({
    "url", "title", "company_name", "location", "apply_url", "salary",
    "description", "employment_level", "employment_type", "jobboard",
    "status", "reason", "current_node",
})


class DatabaseRepository:

    def __init__(self, db_path):
        self.db_path = db_path

        # inside DatabaseRepository (replaces your commented-out stub)
    async def get_user_profile(self, user_id: int) -> dict | None:
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            cursor = await conn.execute(
                "SELECT user_id, name FROM users WHERE user_id = ?",
                (user_id,),
            )
            user = await cursor.fetchone()
            if user is None:
                return None

            cursor = await conn.execute(
                "SELECT company_name FROM banned_companies WHERE user_id = ? ORDER BY company_name",
                (user_id,),
            )
            banned = await cursor.fetchall()

        return {
            "user_id": user["user_id"],
            "name": user["name"],
            "banned_companies": [row["company_name"] for row in banned],
        }


    async def update_user_name(self, user_id: int, name: str) -> bool:
        async with aiosqlite.connect(self.db_path) as conn:
            cursor = await conn.execute(
                "UPDATE users SET name = ? WHERE user_id = ?",
                (name, user_id),
            )
            await conn.commit()
        return cursor.rowcount == 1

    async def ban_company(self, user_id: int, company_name: str):
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute("PRAGMA foreign_keys = ON")
            await conn.execute(
                "INSERT OR IGNORE INTO banned_companies (user_id, company_name) VALUES (?, ?)",
                (user_id, company_name.strip().lower()),
            )
            await conn.commit()

    async def unban_company(self, user_id: int, company_name: str):
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute(
                "DELETE FROM banned_companies WHERE user_id = ? AND company_name = ?",
                (user_id, company_name.strip().lower()),
            )
            await conn.commit()

        # inside DatabaseRepository
    async def get_banned_companies(self, user_id: int) -> list[str]:
        async with aiosqlite.connect(self.db_path) as conn:
            cursor = await conn.execute(
                "SELECT company_name FROM banned_companies WHERE user_id = ? ORDER BY company_name",
                (user_id,),
            )
            rows = await cursor.fetchall()
        return [row[0] for row in rows]


    async def insert(self, record: dict) -> int:

        columns = [k for k, v in record.items()]
        values_question_marks = ', '.join(['?'] * len(columns)) # ?, ?, ?, ?, ?, 
        values = [v for k, v in record.items()]

        async with aiosqlite.connect(self.db_path) as conn:

            cursor = await conn.execute(
               f"""
                INSERT INTO job_applications ({', '.join(columns)})
                VALUES ({values_question_marks})
                """,
                values
            )

            await conn.commit()

            return cursor.lastrowid

    async def update(self, job_id: int, record: dict) -> bool:
        if not record:
            raise ValueError("nothing to update")
        unknown = record.keys() - _UPDATABLE_COLUMNS
        if unknown:
            raise ValueError(f"Unknown columns: {sorted(unknown)}")

        set_clause = ", ".join(f"{col} = ?" for col in record)
        values = [*record.values(), job_id]          # job_id last: matches the WHERE placeholder

        async with aiosqlite.connect(self.db_path) as conn:
            cursor = await conn.execute(
                f"UPDATE job_applications SET {set_clause} WHERE id = ?",
                values,
            )
            await conn.commit()
        return cursor.rowcount == 1              # False if no such job


    async def update_job_status(self, job_id, new_status, reason = ""):
        async with aiosqlite.connect(self.db_path) as conn:

            cursor = await conn.execute(
                """
                    UPDATE job_applications 
                    SET status = ?, reason = ?
                    WHERE id = ?
                """,
                (new_status, reason, job_id)
            )

            if cursor.rowcount != 1:
                raise ValueError(f"Cannot save status: job {job_id} was not found")
            await conn.commit()


    async def check_if_already_applied(self, job_url, applied_url):
        async with aiosqlite.connect(self.db_path) as conn:

            cursor = await conn.execute(
                """
                SELECT 1 FROM job_applications
                WHERE (apply_url IN (?, ?) OR url IN (?, ?))
                  AND status = 'applied'
                LIMIT 1;
                """,
                (job_url or None, applied_url or None,
                 job_url or None, applied_url or None),
            )

            row = await cursor.fetchone()

            if row:
                return True
            else:
                return False


    async def add_event(
        self,
        job_id: int,
        event: str,
        node_name: str,
        job_title: str = "not extracted",
        company_name: str = "not extracted",
    ) -> int:
        async with aiosqlite.connect(self.db_path) as conn:
            await conn.execute("PRAGMA foreign_keys = ON")   # per connection, or the FK isn't enforced
            cursor = await conn.execute(
                """
                INSERT INTO run_events (job_id, node_name, event, job_title, company_name)
                VALUES (?, ?, ?, ?, ?)
                """,
                (job_id, node_name, event, job_title, company_name),
            )
            await conn.commit()
            return cursor.lastrowid

    async def get_job_summary(self, job_id: int) -> dict | None:
        """Return bounded SQL aggregates, never the full event history."""
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute(
                """
                SELECT j.id AS job_id,
                       j.status AS application_status,
                       substr(COALESCE(j.reason, ''), 1, 2000) AS reason,
                       substr(COALESCE(j.title, e.job_title, 'not extracted'), 1, 200) AS job_title,
                       substr(COALESCE(j.company_name, e.company_name, 'not extracted'), 1, 200) AS company_name,
                       CASE
                           WHEN j.status = 'error' THEN 'failed'
                           WHEN j.status IN ('applied', 'rejected', 'not_eligible') THEN 'completed'
                           WHEN e.event LIKE 'Step failed:%' THEN 'needs_attention'
                           WHEN e.node_name = 'human_in_the_loop' THEN 'waiting_for_human'
                           ELSE 'running'
                       END AS state,
                       e.id AS latest_id, substr(e.node_name, 1, 100) AS latest_node,
                       substr(e.event, 1, 500) AS latest_event, e.created_at AS latest_at,
                       (SELECT COUNT(*) FROM run_events WHERE job_id = j.id) AS total,
                       (SELECT MIN(created_at) FROM run_events WHERE job_id = j.id) AS started_at,
                       MAX(0, CAST((
                           julianday(CASE
                               WHEN j.status IN ('applied', 'rejected', 'not_eligible', 'error')
                               THEN j.updated_at ELSE CURRENT_TIMESTAMP END)
                           - julianday(COALESCE(
                               (SELECT MIN(created_at) FROM run_events WHERE job_id = j.id),
                               j.created_at))
                       ) * 86400 AS INTEGER)) AS elapsed_seconds
                FROM job_applications j
                LEFT JOIN run_events e ON e.id = (
                    SELECT id FROM run_events WHERE job_id = j.id ORDER BY id DESC LIMIT 1
                )
                WHERE j.id = ?
                """,
                (job_id,),
            ) as cursor:
                row = await cursor.fetchone()
            if row is None:
                return None
            async with conn.execute(
                """
                SELECT substr(node_name, 1, 100) AS node_name,
                       COUNT(*) AS times, MAX(id) AS last_id
                FROM run_events WHERE job_id = ?
                GROUP BY node_name ORDER BY MIN(id) LIMIT 12
                """,
                (job_id,),
            ) as cursor:
                steps = await cursor.fetchall()
        result = dict(row)
        latest_id = result.pop("latest_id")
        latest_node = result.pop("latest_node")
        latest_event = result.pop("latest_event")
        latest_at = result.pop("latest_at")
        result["latest"] = None if latest_id is None else {
            "id": latest_id, "node_name": latest_node,
            "event": latest_event, "created_at": latest_at,
        }
        result["steps"] = [dict(step) for step in steps]
        result["steps_note"] = "Visited stages, not confirmed completions; at most 12 distinct stages."
        return result

    async def get_job_events(
        self, job_id: int, limit: int = 10, before_id: int | None = None,
    ) -> list[dict]:
        """Return at most 25 events, newest first, with an exclusive ID cursor."""
        limit = max(1, min(limit, 25))
        async with aiosqlite.connect(self.db_path) as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute(
                "SELECT id, node_name, event, created_at FROM run_events "
                "WHERE job_id = ? AND (? IS NULL OR id < ?) ORDER BY id DESC LIMIT ?",
                (job_id, before_id, before_id, limit),
            ) as cursor:
                rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def resolve_job_id(
        self, job_id: int | None = None, job_url: str | None = None,
    ) -> int | None:
        """Resolve an ID or exact posting/application URL; newest ID wins for URLs."""
        if (job_id is None) == (job_url is None):
            raise ValueError("Provide exactly one of job_id or job_url")
        async with aiosqlite.connect(self.db_path) as conn:
            if job_id is not None:
                query = "SELECT id FROM job_applications WHERE id = ?"
                params = (job_id,)
            else:
                query = (
                    "SELECT id FROM job_applications WHERE url = ? OR apply_url = ? "
                    "ORDER BY id DESC LIMIT 1"
                )
                params = (job_url, job_url)
            async with conn.execute(query, params) as cursor:
                row = await cursor.fetchone()
        return row[0] if row else None
