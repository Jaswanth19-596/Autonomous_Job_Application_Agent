"""Read the resume PDF used by the application and outreach workflows."""

import subprocess
from pathlib import Path

from config import resume_pdf_path as RESUME_PDF_PATH


def read_resume_pdf(pdf_path: Path = RESUME_PDF_PATH) -> str:
    """Extract the selectable text from every page of a resume PDF."""
    if not pdf_path.is_file():
        raise FileNotFoundError(f"Resume PDF not found: {pdf_path}")

    try:
        result = subprocess.run(
            ["pdftotext", "-enc", "UTF-8", "-nopgbrk", str(pdf_path.resolve()), "-"],
            capture_output=True,
            encoding="utf-8",
            check=True,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("Resume PDF extraction requires pdftotext from Poppler.") from exc
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"Could not extract resume text from {pdf_path}: {exc.stderr.strip()}") from exc

    text = result.stdout.strip()
    if not text:
        raise ValueError(f"Resume PDF has no selectable text: {pdf_path}")
    return text
