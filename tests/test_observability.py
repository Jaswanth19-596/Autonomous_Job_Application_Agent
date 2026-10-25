"""Checks for independent output components and their workflow integration."""

import ast
import asyncio
from contextlib import redirect_stdout
import io
import json
import logging
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from openpyxl import Workbook, load_workbook
from rich.console import Console

import workflow_observability as workflow
from utilities.application_logging import config
from utilities.terminal_progress import display, timed_human_input
from utilities.timing import Stopwatch, measure_node

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = {"application_logging", "terminal_progress", "timing"}


class SeparationTests(unittest.TestCase):
    def test_imports_do_not_configure_logging_or_open_log_files(self):
        script = """
import importlib, logging
from pathlib import Path
from unittest.mock import patch
before = list(logging.getLogger().handlers)
with patch.object(logging, 'FileHandler') as handler, patch.object(Path, 'mkdir') as mkdir:
    for name in ('timing', 'terminal_progress', 'application_logging'):
        importlib.import_module('utilities.' + name)
    handler.assert_not_called()
    mkdir.assert_not_called()
assert logging.getLogger().handlers == before
"""
        result = subprocess.run(
            [sys.executable, "-B", "-c", script], cwd=ROOT,
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_packages_do_not_import_each_other(self):
        for package in PACKAGES:
            for path in (ROOT / "utilities" / package).glob("*.py"):
                for node in ast.walk(ast.parse(path.read_text())):
                    if isinstance(node, ast.Import):
                        modules = [alias.name for alias in node.names]
                    elif isinstance(node, ast.ImportFrom):
                        self.assertLessEqual(node.level, 1, str(path))
                        modules = [node.module or ""]
                    else:
                        continue
                    for module in modules:
                        for other in PACKAGES - {package}:
                            self.assertFalse(
                                module == f"utilities.{other}" or module.startswith(f"utilities.{other}."),
                                f"{path} imports {other}",
                            )

    def test_application_logging_writes_only_its_explicit_destination(self):
        root = logging.getLogger()
        previous_level = root.level
        previous_handlers = list(root.handlers)
        levels = {name: logger.level for name, logger in logging.Logger.manager.loggerDict.items()
                  if isinstance(logger, logging.Logger)}
        try:
            with TemporaryDirectory() as directory:
                path = Path(directory) / "app.log"
                with patch.object(config, "LOGS_DIR", Path(directory)), patch.object(config, "APP_LOG_FILE_PATH", path):
                    config.setup_application_logging()
                    config.setup_application_logging()
                    handlers = [h for h in root.handlers if getattr(h, "baseFilename", None) == str(path)]
                    self.assertEqual(len(handlers), 1)
                    output = io.StringIO()
                    with redirect_stdout(output):
                        logging.getLogger("application_nodes").warning("test event", extra={"job_id": "123"})
                    handlers[0].flush()
                    self.assertIn("job_id", path.read_text())
                    self.assertEqual(output.getvalue(), "")
                    root.removeHandler(handlers[0])
                    handlers[0].close()
        finally:
            for handler in list(root.handlers):
                if handler not in previous_handlers:
                    root.removeHandler(handler)
                    handler.close()
            root.setLevel(previous_level)
            for name, logger in logging.Logger.manager.loggerDict.items():
                if isinstance(logger, logging.Logger):
                    logger.setLevel(levels.get(name, logging.NOTSET))


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.output = io.StringIO()
        self.console_patch = patch.object(display, "console", Console(file=self.output, width=160))
        self.console_patch.start()
        self.addCleanup(self.console_patch.stop)

    def test_terminal_wrapper_does_not_modify_results(self):
        result = {"answer": 42}
        wrapped = display.trace_node_progress(lambda state: result)
        self.assertIs(wrapped({}), result)
        self.assertEqual(result, {"answer": 42})

    def test_stopwatch_and_measurement_use_an_injected_sink(self):
        clock = iter([10.0, 12.5])
        self.assertEqual(Stopwatch(clock=lambda: next(clock)).elapsed_seconds, 2.5)
        result = {"answer": 42}
        seen = []
        def sink(state, value, name, elapsed):
            seen.append((value, elapsed))
            return value
        with patch("utilities.timing.nodes.Stopwatch") as timer:
            timer.return_value.elapsed_seconds = 1.25
            self.assertIs(measure_node(lambda state: result, on_complete=sink)({}), result)
        self.assertEqual(seen, [(result, 1.25)])
        self.assertEqual(result, {"answer": 42})

    def test_sync_and_async_trace_preserve_results_and_exceptions(self):
        @workflow.trace_node
        def sync_probe(state):
            return {"answer": 42}
        @workflow.trace_node
        async def async_probe(state):
            return {"application_metrics": {}}
        @workflow.trace_node
        async def failure(state):
            raise ValueError("failed probe")
        result = sync_probe({})
        self.assertEqual(result["answer"], 42)
        self.assertNotIn("application_metrics", result)
        self.assertEqual(asyncio.run(async_probe({})), {"application_metrics": {}})
        with self.assertRaisesRegex(ValueError, "failed probe"):
            asyncio.run(failure({}))
        self.assertIn("failure — failed", self.output.getvalue())

    def test_progress_can_be_quiet_but_still_reports_failure(self):
        result = asyncio.run(workflow.await_with_progress("probe", "work", asyncio.sleep(0, result=42), show_progress=False))
        self.assertEqual(result, 42)
        self.assertEqual(self.output.getvalue(), "")
        async def failure():
            raise ValueError("activity failed")
        with self.assertRaisesRegex(ValueError, "activity failed"):
            asyncio.run(workflow.await_with_progress("probe", "work", failure(), show_progress=False))
        self.assertIn("Failed: work", self.output.getvalue())

    def test_completed_attempt_writes_only_business_status(self):
        with patch("workbook.jobs_workbook.update_job_row") as update:
            result = workflow.finish_application_tracking(
                {"job_details": {"id": "123"}}, "Applied",
                workbook_path="unused.xlsx", workbook_updates={"application_status": "Applied"},
            )
        update.assert_called_once_with(Path("unused.xlsx"), "123", {"application_status": "Applied"})
        self.assertEqual(result, {})

    def test_business_status_write_failure_still_propagates(self):
        with patch("workbook.jobs_workbook.update_job_row", side_effect=RuntimeError("upload failed")):
            with self.assertRaisesRegex(RuntimeError, "upload failed"):
                workflow.finish_application_tracking(
                    {"job_details": {"id": "123"}}, "Applied", workbook_path="unused.xlsx",
                    workbook_updates={"application_status": "Applied"},
                )
        self.assertEqual(self.output.getvalue(), "")

    def test_terminal_redaction_and_human_input_timeout_remain_available(self):
        display.log_workflow_event("probe", password="private-value")
        self.assertNotIn("private-value", self.output.getvalue())
        self.assertIn("REDACTED", self.output.getvalue())
        output = io.StringIO()
        result = asyncio.run(timed_human_input("Question?", timeout_seconds=0, stream=io.StringIO(), output=output))
        self.assertEqual(result, {"human_input_timed_out": True})
        self.assertIn("Time expired", output.getvalue())


if __name__ == "__main__":
    unittest.main()
