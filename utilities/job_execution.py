"""Job boundaries for the CLI runner; telemetry never runs inside graph nodes."""
import asyncio
import logging
from uuid import uuid4

from utilities.langsmith_metrics import collect_pending_safely, enqueue, project_name

logger = logging.getLogger(__name__)


async def invoke_job_segments(workflow, value, config):
    while True:
        snapshot = await workflow.aget_state(config)
        job_id = snapshot.values.get("metrics_job_id") if snapshot.next and "dispatch_job" not in snapshot.next else None
        run_config = {**config, "metadata": dict(config.get("metadata") or {})}
        run_config["metadata"].pop("job_id", None)
        if job_id:
            run_config["metadata"]["job_id"] = job_id
            run_config["run_id"] = run_id = uuid4()
            try:
                await asyncio.to_thread(enqueue, job_id, run_id, project_name())
            except Exception:
                logger.exception("Could not queue metrics import for job %s", job_id)
        try:
            result = await workflow.ainvoke(value, config=run_config)
        finally:
            if job_id:
                await asyncio.to_thread(collect_pending_safely)
        # Real human interrupts belong to the caller. Empty static interrupts
        # simply end this trace and start a new trace for the next job segment.
        if result.get("__interrupt__"):
            return result
        snapshot = await workflow.aget_state(config)
        if not snapshot.next:
            return result
        value = None
