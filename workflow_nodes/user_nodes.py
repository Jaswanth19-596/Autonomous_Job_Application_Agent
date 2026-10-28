"""Nodes for initialization, user interaction, and queue dispatch."""

from workflow_observability import append_run_event
from langgraph.runtime import Runtime
from utilities.contexts import AppContext

from utilities.jev import JevTokenLimitExceededException
import asyncio
import json
import logging
from pathlib import Path

from langgraph.types import interrupt

from workflow_nodes.node_shared import (
    get_custom_model_with_tools,
    visible_response_text,
)
from prompts import load_prompt
from utilities.terminal_progress import print_message
from workflow_observability import await_with_progress, trace_node
from utilities.jev import use_jev
from langchain_core.messages import SystemMessage, HumanMessage

logger = logging.getLogger(__name__)


@trace_node
async def initialize_user_data(state, runtime: Runtime[AppContext]):
    """Load user profile, resume, and file paths so the graph is self-contained.

    This node runs first, making the graph work both from main() and
    LangGraph Studio without requiring external input.
    """
    await append_run_event(state, runtime, "initialize_user_data", "Loading your profile and resume.")
    node_name = "initialize_user_data"
    project_root = Path(__file__).resolve().parent.parent

    logger.info("INITIALIZE_USER_DATA.entered")

    # Load user profile
    with (project_root / "user/user_profile.json").open(encoding="utf-8") as f:
        user_profile = json.load(f)

    # Load resume text
    resume_data = (project_root / "user/resume.txt").read_text(encoding="utf-8")

    # Load every project brief. Keeping the filename with its content gives
    # downstream resume-customization prompts clear boundaries between projects.
    projects_dir = project_root / "user/projects"
    if not projects_dir.is_dir():
        raise FileNotFoundError(f"Projects directory not found: {projects_dir}")
    projects = "\n\n".join(
        f"# {project_file.relative_to(projects_dir)}\n\n"
        f"{project_file.read_text(encoding='utf-8')}"
        for project_file in sorted(path for path in projects_dir.rglob("*") if path.is_file())
    )

    # Preserve source filenames so answers can cite specific experience briefs.
    experiences_dir = project_root / "user/experience"
    experiences = "\n\n".join(
        f"# {path.relative_to(experiences_dir)}\n\n{path.read_text(encoding='utf-8')}"
        for path in sorted(experiences_dir.rglob("*.md")) if path.is_file()
    )

    # Resolve resume PDF path
    resume_file_path = project_root / "user/resume.pdf"
    if not resume_file_path.is_file():
        raise FileNotFoundError(f"Resume file not found: {resume_file_path}")

    reference_resume_path = project_root / "user/master_resume.tex"
    if not reference_resume_path.is_file():
        raise FileNotFoundError(
            f"Resume LaTeX template not found: {reference_resume_path}"
        )

    reference_cover_letter_path = project_root / "user/master_cover_letter.tex"

    logger.debug(f"The resume file path: {resume_file_path}")
    logger.debug(f"The reference resume path: {reference_resume_path}")
    logger.debug(f"The reference cover letter path: {reference_cover_letter_path}")

    logger.info("INITIALIZE_USER_DATA.completed")

    return {
        "user_profile": user_profile,
        "resume_data": resume_data,
        "projects": projects,
        "experiences": experiences,
        "resume_file_path": str(resume_file_path),
        "reference_resume_path": str(reference_resume_path),
        "reference_cover_letter_path": str(reference_cover_letter_path) if reference_cover_letter_path.is_file() else "",
        "actual_job_url": "",
        "is_job_valid_messages": [
            SystemMessage(content=load_prompt("job_verifier/system.txt")),
            HumanMessage(
                content=load_prompt("job_verifier/user.txt", job_url=state["job_url"])
            ),
        ],
    }
