
import os

import httpx
from dotenv import load_dotenv

load_dotenv()

URL = "https://jobright.ai/swan/recommend/list/jobs"


async def get_jobright_jobs(count=20, position=0):
    cookie = os.getenv("JOBRIGHT_COOKIE")
    print(cookie)

    if not cookie:
        raise ValueError("Missing JOBRIGHT_COOKIE")

    params = {
        "refresh": str(position == 0).lower(),
        "sortCondition": 1,
        "position": position,
        "count": count,
        "syncRerank": "true",
    }

    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(
            URL,
            params=params,
            headers={
                "Cookie": cookie,
                "Accept": "application/json",
            },
        )

        response.raise_for_status()
        return response.json()
