
import asyncio
import json
from pathlib import Path

from temp1 import get_jobright_jobs


async def main():
    response = await get_jobright_jobs()

    jobs = [
        {
            "company": entry.get("companyResult", {}).get("companyName"),
            "position": entry.get("jobResult", {}).get("jobTitle"),
        }
        for entry in response["result"]["jobList"]
    ]

    for i, job in enumerate(jobs, 1):
        print(f"{i}. {job['company']} — {job['position']}")

    output_file = Path(__file__).parent / "jobright_jobs.json"

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(jobs, f, indent=2, ensure_ascii=False)

    print(f"\nSaved {len(jobs)} jobs to {output_file}")


if __name__ == "__main__":
    asyncio.run(main())
