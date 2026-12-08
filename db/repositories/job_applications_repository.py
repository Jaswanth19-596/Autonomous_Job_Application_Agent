import asyncio
import aiosqlite


class JobApplicationsRepository:

    def __init__(self, db_path):
        self.db_path = db_path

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


    async def update(self, job_id: int, user_id: int, record: dict) -> bool:
        if not record:
            raise ValueError("nothing to update")
        
        if 'user_id' in record:
            del record['user_id']
        if 'id' in record:
            del record['id']

        set_clause = ", ".join(f"{col} = ?" for col in record)
        values = [*record.values(), job_id, user_id]          # job_id last: matches the WHERE placeholder

        async with aiosqlite.connect(self.db_path) as conn:
            cursor = await conn.execute(
                f"UPDATE job_applications SET {set_clause} WHERE id = ? and user_id = ?",
                values
            )
            await conn.commit()
        return cursor.rowcount == 1              # False if no such job


    async def check_if_already_applied(self, job_url, applied_url, user_id):
        async with aiosqlite.connect(self.db_path) as conn:

            cursor = await conn.execute(
                """
                SELECT 1 FROM job_applications
                WHERE (apply_url IN (?, ?) OR url IN (?, ?))
                  AND status = 'applied' AND user_id = ?
                LIMIT 1;
                """,
                (job_url or None, applied_url or None,
                 job_url or None, applied_url or None, user_id),
            )

            row = await cursor.fetchone()

            if row:
                return True
            else:
                return False


    async def update_job_status(self, job_id, user_id, new_status, reason = ""):
        async with aiosqlite.connect(self.db_path) as conn:

            cursor = await conn.execute(
                """
                    UPDATE job_applications 
                    SET status = ?, reason = ?
                    WHERE id = ? and user_id = ?
                """,
                (new_status, reason, job_id, user_id)
            )

            if cursor.rowcount != 1:
                raise ValueError(f"Cannot save status: job {job_id} was not found")
            await conn.commit()



