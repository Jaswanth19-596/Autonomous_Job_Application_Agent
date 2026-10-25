"""Regression checks for local workbook access and rejected-job persistence."""
from pathlib import Path
from unittest.mock import patch

import pytest
from openpyxl import Workbook, load_workbook

from workbook.jobs_workbook import get_job_row, update_job_row
from workbook.pending_jobs import _write_pending_job_records, _pending_job_records
from workbook.invalid_jobs import move_failed_job
from workbook.storage import workbook_exists, workbook_file


def test_local_status_update_preserves_job_and_other_sheets(tmp_path):
    path = tmp_path / "applied_jobs.xlsx"
    book = Workbook()
    book.active.append(["id", "title", "application_status"])
    book.active.append(["123", "Engineer", "Pending"])
    book.create_sheet("Notes")["A1"] = "Keep this"
    book.save(path)
    book.close()
    assert workbook_exists(path)
    with workbook_file(path, write=True) as local:
        assert local == path
    update_job_row(str(path), "123", {"application_status": "Applied"})
    row = get_job_row(path, "123")
    assert row["application_status"] == "Applied"
    assert row["title"] == "Engineer"
    book = load_workbook(path)
    assert book["Notes"]["A1"].value == "Keep this"
    book.close()
    assert not workbook_exists(tmp_path / "missing.xlsx")


def test_rejected_job_is_saved_locally_before_pending_removal(tmp_path):
    pending = tmp_path / "pending_jobs.xlsx"
    invalid = tmp_path / "invalid_jobs.xlsx"
    url = "https://example.com/jobs/123"
    _write_pending_job_records(pending, [{"url": url}])
    with patch("workbook.invalid_jobs._save_failed_job", side_effect=OSError("disk full")):
        with pytest.raises(OSError, match="disk full"):
            move_failed_job(pending, invalid, url, "Not eligible")
    assert len(_pending_job_records(pending)) == 1
    move_failed_job(pending, invalid, url, "Not eligible")
    assert _pending_job_records(pending) == []
    book = load_workbook(invalid)
    assert list(book.active.values)[1][1:] == (url, "Not eligible")
    book.close()
