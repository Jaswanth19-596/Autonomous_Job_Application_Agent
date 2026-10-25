import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Run
from unittest.mock import Mock, patch

import pytest
from utilities.langsmith_metrics import aggregate, collect_job_metrics, connect, enqueue, collect_pending
from utilities.job_execution import invoke_job_segments


def run(id, parent=None, name="node", kind="chain", cost=None, error=None, job="job", trace="root"):
    return Run(id=id, parent_run_id=parent, trace_id=trace, name=name, run_type=kind,
               total_cost=cost, total_tokens=10 if kind == "llm" else None,
               prompt_tokens=7 if kind == "llm" else None, completion_tokens=3 if kind == "llm" else None,
               start_time=datetime(2026, 10, 23, tzinfo=timezone.utc),
               end_time=datetime(2026, 10, 23, 0, 1, tzinfo=timezone.utc), error=error,
               extra={"metadata": {"job_id": job}})


def test_nested_runs_multiple_roots_and_unknown_cost():
    roots = [run("root", cost=Decimal("0.2")), run("resume", cost=None, trace="resume")]
    runs = [*roots, run("node1", "root"), run("tool", "node1", kind="tool"),
            run("llm1", "tool", kind="llm", cost=Decimal("0.2")),
            run("node2", "resume"), run("llm2", "node2", kind="llm", error="failed")]
    rows, cost = aggregate(roots, runs + [runs[-1]])
    assert cost is None
    assert len(rows) == 1
    assert rows[0]["llm_calls"] == 2 and rows[0]["tool_calls"] == 1
    assert rows[0]["total_tokens"] == 20
    assert rows[0]["total_cost_usd"] is None
    assert rows[0]["execution_status"] == "error"
    assert rows[0]["error_message"] == "failed"


def test_missing_parent_rejected():
    with pytest.raises(ValueError, match="ancestry"):
        aggregate([run("root")], [run("orphan", "missing", kind="llm")])


def test_idempotent_import_and_missing_trace_preserves_previous_data():
    root = run("root", cost=Decimal("0.2"))
    client = Mock()
    client.list_runs.side_effect = lambda **kw: [root] if kw.get("is_root") else [root, run("node", "root"), run("llm", "node", kind="llm", cost=Decimal("0.2"))]
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / "metrics.db"
        for _ in range(2):
            enqueue("job", "root", database=db)
            collect_job_metrics("job", client=client, database=db, retry_delay=0, expected_run_ids=["root"])
        with connect(db) as conn:
            assert conn.execute("SELECT COUNT(*) FROM application_metrics").fetchone()[0] == 1
            assert conn.execute("SELECT COUNT(*) FROM pending_metrics").fetchone()[0] == 0
        client.list_runs.return_value = []
        client.list_runs.side_effect = None
        with pytest.raises(ValueError):
            collect_job_metrics("job", client=client, database=db, retry_delay=0)
        with connect(db) as conn:
            assert conn.execute("SELECT total_cost_usd FROM jobs").fetchone()[0] == 0.2


def test_collector_failure_remains_queued():
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / "metrics.db"
        enqueue("job", "root", database=db)
        with patch("utilities.langsmith_metrics.collect_job_metrics", side_effect=RuntimeError("offline")):
            assert collect_pending(database=db) == 1
        with connect(db) as conn:
            assert conn.execute("SELECT COUNT(*) FROM pending_metrics").fetchone()[0] == 1


def test_real_graph_batch_and_human_resume_have_separate_job_roots():
    from typing import TypedDict
    from langgraph.graph import StateGraph, START, END
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import interrupt, Command
    class State(TypedDict, total=False):
        metrics_job_id: str
        index: int
    graph = StateGraph(State)
    def dispatch(state):
        index = state.get("index", 0) + 1
        return {"index": index, "metrics_job_id": str(index)}
    def work(state):
        interrupt("approve")
        return {}
    graph.add_node("dispatch_job", dispatch)
    graph.add_node("work", work)
    graph.add_node("close_application_browser", lambda state: {})
    graph.add_edge(START, "dispatch_job")
    graph.add_edge("dispatch_job", "work")
    graph.add_edge("work", "close_application_browser")
    graph.add_conditional_edges("close_application_browser", lambda s: "dispatch_job" if s["index"] < 2 else END)
    compiled = graph.compile(checkpointer=InMemorySaver(), interrupt_after=["dispatch_job", "close_application_browser"])
    async def exercise():
        config = {"configurable": {"thread_id": "test"}}
        result = await invoke_job_segments(compiled, {}, config)
        assert result["__interrupt__"]
        result = await invoke_job_segments(compiled, Command(resume="yes"), config)
        assert result["__interrupt__"]
        result = await invoke_job_segments(compiled, Command(resume="yes"), config)
        assert not result.get("__interrupt__")
    from langsmith import tracing_context
    with tracing_context(enabled=False), patch("utilities.job_execution.enqueue") as queue, patch("utilities.job_execution.collect_pending_safely"):
        asyncio.run(exercise())
    assert [call.args[0] for call in queue.call_args_list] == ["1", "1", "2", "2"]
    assert len({call.args[1] for call in queue.call_args_list}) == 4


def test_reset_preserves_checkpoint_extension_values_and_job_rows():
    import sqlite3
    import ormsgpack
    from scripts.reset_metrics import clear_checkpoints, clear_workbook
    from openpyxl import Workbook, load_workbook
    with TemporaryDirectory() as tmp:
        db = Path(tmp) / "checkpoint.db"
        extension = ormsgpack.Ext(42, b"opaque-existing-job-state")
        payload = {"channel_values": {"job_details": extension, "application_metrics": {"tokens": 5}}}
        with sqlite3.connect(db) as conn:
            conn.execute("CREATE TABLE checkpoints(type TEXT,checkpoint BLOB)")
            conn.execute("CREATE TABLE writes(channel TEXT)")
            conn.execute("INSERT INTO checkpoints VALUES (?,?)", ("msgpack", ormsgpack.packb(payload)))
        assert clear_checkpoints(db) == 1
        with sqlite3.connect(db) as conn:
            result = ormsgpack.unpackb(conn.execute("SELECT checkpoint FROM checkpoints").fetchone()[0], ext_hook=ormsgpack.Ext)
        assert ormsgpack.packb(result["channel_values"]["job_details"]) == ormsgpack.packb(extension)
        assert "application_metrics" not in result["channel_values"]
        path = Path(tmp) / "jobs.xlsx"
        book = Workbook()
        book.active.append(["id", "application_status", "total_tokens", "title"])
        book.active.append(["job", "Applied", 123, "Engineer"])
        book.save(path)
        book.close()
        assert clear_workbook(path) == 1
        book = load_workbook(path)
        assert list(book.active.values)[1] == ("job", "Applied", None, "Engineer")
        book.close()
