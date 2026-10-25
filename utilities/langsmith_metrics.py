"""Import LangSmith traces into SQLite, independently of agent execution.

Only LLM leaves contribute usage; chain aggregates must never be added to them.
A refresh replaces all rows for the job transactionally, so retries are idempotent.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path

logger = logging.getLogger(__name__)
DEFAULT_DATABASE = Path(__file__).resolve().parents[1] / "data/application_metrics.db"
SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY, total_cost_usd REAL, metrics_collected_at TEXT
);
CREATE TABLE IF NOT EXISTS application_metrics (
    job_id TEXT NOT NULL REFERENCES jobs(job_id), node_name TEXT NOT NULL,
    node_started_at TEXT, node_finished_at TEXT, execution_status TEXT NOT NULL,
    error_message TEXT, llm_calls INTEGER NOT NULL, tool_calls INTEGER NOT NULL,
    total_cost_usd REAL, total_tokens INTEGER, prompt_tokens INTEGER,
    completion_tokens INTEGER, PRIMARY KEY(job_id, node_name)
);
CREATE TABLE IF NOT EXISTS pending_metrics (
    job_id TEXT NOT NULL, run_id TEXT NOT NULL, project TEXT NOT NULL,
    PRIMARY KEY(job_id, run_id)
);
"""


def database_path():
    return Path(os.getenv("JOB_AGENT_METRICS_DB", str(DEFAULT_DATABASE)))


@contextmanager
def connect(database=None):
    path = Path(database) if database is not None else database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    try:
        conn.executescript(SCHEMA)
        with conn:
            yield conn
    finally:
        conn.close()


def project_name():
    return os.getenv("LANGSMITH_PROJECT") or os.getenv("LANGCHAIN_PROJECT") or "JobApplicationAgent"


def nullable_sum(values):
    values = list(values)
    return None if any(value is None for value in values) else sum(values)


def aggregate(roots, runs):
    """Resolve ancestry explicitly; reject incomplete trees instead of guessing."""
    by_id = {str(run.id): run for run in runs}
    root_ids = {str(root.id) for root in roots}
    grouped = defaultdict(dict)
    for run in by_id.values():
        if str(run.id) in root_ids:
            continue
        ancestor = run
        visited = set()
        while str(ancestor.parent_run_id) not in root_ids:
            key = str(ancestor.id)
            if key in visited or str(ancestor.parent_run_id) not in by_id:
                raise ValueError(f"Incomplete trace ancestry for run {run.id}")
            visited.add(key)
            ancestor = by_id[str(ancestor.parent_run_id)]
        grouped[ancestor.name][str(run.id)] = run
    rows = []
    for name, members in sorted(grouped.items()):
        members = list(members.values())
        llms = [r for r in members if r.run_type == "llm"]
        errors = list(dict.fromkeys(str(r.error) for r in members if r.error))
        starts = [r.start_time for r in members if r.start_time]
        ends = [r.end_time for r in members if r.end_time]
        incomplete = any(r.end_time is None for r in members)
        row = {
            "node_name": name,
            "node_started_at": min(starts).isoformat() if starts else None,
            "node_finished_at": None if incomplete else max(ends).isoformat() if ends else None,
            "execution_status": "error" if errors else "running" if incomplete else "success",
            "error_message": "\n".join(errors) or None,
            "llm_calls": len(llms),
            "tool_calls": sum(r.run_type == "tool" for r in members),
        }
        for column, field in (("total_cost_usd", "total_cost"), ("total_tokens", "total_tokens"),
                              ("prompt_tokens", "prompt_tokens"), ("completion_tokens", "completion_tokens")):
            value = nullable_sum(getattr(r, field, None) for r in llms)
            row[column] = float(value) if column == "total_cost_usd" and value is not None else value
        rows.append(row)
    cost = nullable_sum(getattr(root, "total_cost", None) for root in roots)
    return rows, float(cost) if cost is not None else None


def collect_job_metrics(job_id, *, project=None, database=None, client=None,
                        expected_run_ids=(), attempts=3, retry_delay=2):
    from langsmith import Client
    client = client or Client()
    project = project or project_name()
    # JSON encoding quotes user-controlled job IDs safely in the filter language.
    query = f'and(eq(metadata_key, "job_id"), eq(metadata_value, {json.dumps(str(job_id))}))'
    previous = None
    for attempt in range(attempts):
        try:
            roots = list({str(r.id): r for r in client.list_runs(
                project_name=project, is_root=True, filter=query
            )}.values())
            # Verify the exact metadata pair as well as the server-side filter.
            roots = [r for r in roots if str((r.extra or {}).get("metadata", {}).get("job_id")) == str(job_id)]
            if not roots or not set(map(str, expected_run_ids)).issubset({str(r.id) for r in roots}):
                raise ValueError("Job roots have not arrived in LangSmith yet")
            runs = {}
            for trace_id in {str(r.trace_id) for r in roots}:
                runs.update({str(r.id): r for r in client.list_runs(project_name=project, trace_id=trace_id)})
            if any(r.end_time is None for r in roots) or not runs:
                raise ValueError("Job traces are still uploading")
            rows, cost = aggregate(roots, list(runs.values()))
            if any(row["execution_status"] == "running" for row in rows):
                raise ValueError("Child runs are still uploading")
            signature = json.dumps([rows, cost], sort_keys=True)
            # Require two matching snapshots to allow asynchronous child uploads.
            if signature != previous:
                previous = signature
                raise ValueError("Waiting for a stable trace snapshot")
            break
        except Exception:
            if attempt + 1 >= attempts:
                raise
            time.sleep(retry_delay)
    else:
        raise ValueError("At least two collection attempts are required")
    with connect(database) as conn:
        conn.execute("INSERT INTO jobs(job_id,total_cost_usd,metrics_collected_at) VALUES (?,?,datetime('now')) "
                     "ON CONFLICT(job_id) DO UPDATE SET total_cost_usd=excluded.total_cost_usd, "
                     "metrics_collected_at=excluded.metrics_collected_at", (str(job_id), cost))
        conn.execute("DELETE FROM application_metrics WHERE job_id=?", (str(job_id),))
        for row in rows:
            columns = ["job_id", *row]
            conn.execute(f"INSERT INTO application_metrics ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
                         [str(job_id), *row.values()])
        for run_id in expected_run_ids:
            conn.execute("DELETE FROM pending_metrics WHERE job_id=? AND run_id=?", (str(job_id), str(run_id)))
    return rows, cost


def enqueue(job_id, run_id, project=None, database=None):
    with connect(database) as conn:
        conn.execute("INSERT OR IGNORE INTO pending_metrics VALUES (?,?,?)",
                     (str(job_id), str(run_id), project or project_name()))


def collect_pending(*, database=None):
    from langchain_core.tracers.langchain import wait_for_all_tracers
    wait_for_all_tracers()
    with connect(database) as conn:
        pending = conn.execute("SELECT job_id,run_id,project FROM pending_metrics").fetchall()
    groups = defaultdict(list)
    for job_id, run_id, project in pending:
        groups[job_id, project].append(run_id)
    failures = 0
    for (job_id, project), run_ids in groups.items():
        try:
            collect_job_metrics(job_id, project=project, database=database, expected_run_ids=run_ids)
        except Exception:
            failures += 1
            logger.exception("LangSmith metrics import failed for job %s; retained for retry", job_id)
    return failures


def collect_pending_safely():
    """No telemetry error may change the outcome of an application."""
    try:
        collect_pending()
    except Exception:
        logger.exception("Unable to import LangSmith metrics; retry with python -m scripts.collect_metrics")
