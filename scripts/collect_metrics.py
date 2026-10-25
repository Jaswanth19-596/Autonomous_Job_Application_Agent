"""Run with python -m scripts.collect_metrics [--job-id ID] [--project NAME]."""
import argparse
from dotenv import load_dotenv
from utilities.langsmith_metrics import collect_job_metrics, collect_pending


def main():
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job-id")
    parser.add_argument("--project")
    parser.add_argument("--database")
    args = parser.parse_args()
    if args.job_id:
        collect_job_metrics(args.job_id, project=args.project, database=args.database)
        return 0
    return 1 if collect_pending(database=args.database) else 0


if __name__ == "__main__":
    raise SystemExit(main())
