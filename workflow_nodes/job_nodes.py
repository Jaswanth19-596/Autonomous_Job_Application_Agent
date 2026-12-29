"""Nodes for validation, extraction, persistence, and resume preparation."""

from workflow_observability import append_run_event

from utilities.jev import JevTokenLimitExceededException
import json
import logging
import random
import time
from pathlib import Path

from config import PROJECT_ROOT, browser_resume_path, jev_questions
from prompts import load_prompt
from utilities.latex import safe_resume_filename_part
from utilities.resume_pdf import RESUME_PDF_PATH, read_resume_pdf
from utilities.resume_tailoring import (
    ResumeEdits,
    compile_tailored_resume,
    relevant_resume_evidence,
    resume_slots,
)
from utilities.terminal_progress import log_node_stage
from workflow_observability import await_with_progress, trace_node
from utilities.jev import use_jev
from langchain_core.messages import SystemMessage, HumanMessage
from pydantic import HttpUrl, ValidationError
from custom_exceptions.exceptions import StructuredOutputError
from langgraph.runtime import Runtime
from langgraph.types import Overwrite
from utilities.mapper import to_database_record
from utilities.contexts import AppContext

from utilities.opencode import get_custom_structured_model, opencode_session_headers

logger = logging.getLogger(__name__)


@trace_node
async def is_job_valid(state, runtime: Runtime[AppContext]):
    # Logging
    await append_run_event(state, runtime, "is_job_valid", "Checking job eligibility and previous applications.")
    node_name = "is_job_valid"
    log_node_stage(node_name, "Started — connecting to browser tools")

    repo = runtime.context.job_applications_repo
    user_id = runtime.context.user_id

    # Check if job URL already exists in applied_jobs.xlsx
    is_already_applied =  await repo.check_if_already_applied(state['job_url'], state['actual_job_url'], user_id)

    if is_already_applied:
        await append_run_event(state, runtime, node_name, "Eligibility check stopped: a previous application record already exists.")
        return {
            "validation_phase": "NOT_ELIGIBLE",
            "reason_for_not_applying": "Job URL already exists",
            "is_applied": False,
        }

    model = runtime.context.model
    mcp_tools = runtime.context.mcp_client.get_tools(['chrome'])

    model_with_tools = model.bind_tools(mcp_tools, extra_headers = opencode_session_headers())

    messages = state["is_job_valid_messages"]

    response = await await_with_progress(
        node_name,
        "Agent is inspecting the job listing",
        model_with_tools.ainvoke(messages),
    )

    if response.tool_calls:
        return {
            "validation_phase": "NEEDS_TOOLS",
            "tool_call_origin": "is_job_valid",
            "is_job_valid_messages": [response]
        }

    log_node_stage(node_name, "Jev is deciding if the job is valid or not")

    jev_output = None

    while(True):
        try:
            jev_output = use_jev(
                json.dumps({
                    "conversation": [
                        {"role": message.type, "content": message.content}
                        for message in [*messages, response]
                    ],
                }),
                questions=jev_questions["job_validation"],
            )
            break
        except JevTokenLimitExceededException as e:
            logger.error("Token limit exceeded for job validation, Trimming messages for next attempt")
            
            trimmed_messages = []
            for i in range(2,-4):
                trimmed_messages.append(messages[i])

            messages = trimmed_messages
            
    await append_run_event(state, runtime, node_name,
        "Eligibility confirmed." if jev_output['valid_job']['choice'] == "ELIGIBLE"
        else f"Job not eligible: {jev_output['invalid_job_reason']['choice']}")
    return {
        "validation_phase": jev_output['valid_job']['choice'],
        "reason_for_not_applying": jev_output['invalid_job_reason']['choice'],
        "is_applied": False,
        "application_status": "Not Applied"
    }


@trace_node
async def extract_job_details(state, runtime: Runtime[AppContext]):
    """Gather browser evidence and save structured details for the target job."""
    node_name = "extract_job_details"
    job_url = state["job_url"]
    messages = state.get("extract_job_details_messages")
    if not messages:
        await append_run_event(state, runtime, node_name, "Extracting job details.")
        messages = [
            SystemMessage(content=load_prompt("fetch_job_description/system.txt")),
            HumanMessage(content=load_prompt("fetch_job_description/user.txt", job_url=job_url)),
        ]
        new_messages = messages
    else:
        new_messages = []

    model = runtime.context.model
    browser_tools = runtime.context.mcp_client.get_tools(["chrome"])
    model_with_tools = model.bind_tools(browser_tools, extra_headers=opencode_session_headers())
    response = await await_with_progress(
        node_name,
        "Agent is reading the job listing",
        model_with_tools.ainvoke(messages),
    )

    if response.tool_calls:
        return {
            "extraction_phase": "NEEDS_TOOLS",
            "tool_call_origin": node_name,
            "extract_job_details_messages": [*new_messages, response],
        }

    structured_model = get_custom_structured_model(model, "job_details_model")
    structured_messages = [
        SystemMessage(content=load_prompt("fetch_job_description/structured_system.txt")),
        *messages[1:],
        response,
    ]

    job_details = None
    for attempt in range(3):
        try:
            job_details = await await_with_progress(
                node_name,
                "Agent is extracting job details",
                structured_model.ainvoke(structured_messages),
            )
            if job_details is None:
                raise StructuredOutputError("No structured tool call was returned")
            break

        except StructuredOutputError as error:
            logger.warning("EXTRACT_JOB_DETAILS.structured_output.no_structured_output_tool_call", extra={"error": error, "job_url": job_url})
            structured_messages.append(HumanMessage(content=(
                "No structured tool call was returned. "
                "Call the JobDetailsModel tool with the result as its arguments. "
                "Do not return the JSON as ordinary response text."
            )))
        except ValidationError as error:
            logger.warning("EXTRACT_JOB_DETAILS.structured_output.validation_failed", extra={"error": error, "job_url": job_url})
            issues = "; ".join(
                f"{'.'.join(map(str, item['loc']))}: {item['msg']}"
                for item in error.errors(include_input=False, include_url=False)
            )
            structured_messages.append(HumanMessage(content=(
                f"The structured output failed validation: {issues}. "
                "Return a corrected result using the job-page evidence above. "
                "Call the JobDetailsModel tool with the result as its arguments."
            )))

    if job_details is None:
        logger.error("EXTRACT_JOB_DETAILS.structured_output.missing", extra={"job_url": job_url})
        raise StructuredOutputError("Model didn't produce the structured output")

    log_node_stage(node_name, "Completed — job details extracted")
    logger.debug("Extracted job details: %s", job_details)

    repo = runtime.context.job_applications_repo
    user_id = runtime.context.user_id
    record = to_database_record(job_details)

    await repo.update(state['job_id'], user_id, record)
    await append_run_event({**state, "job_details": job_details}, runtime, node_name, "Job details extracted and saved.")
    
    return {
        "extraction_phase": "COMPLETE",
        "extract_job_details_messages": Overwrite([]),
        "job_details": job_details,
    }


# Turn this off to resume job-specific tailoring.
_USE_PROVIDED_RESUME = True


@trace_node
async def customize_resume(state, runtime: Runtime[AppContext]):
    node_name = "customize_resume"
    job_details = state.get("job_details")
    projects = state.get("projects")

    # Older checkpoints predate the experiences state field. Recover the briefs
    # from disk instead of silently omitting them when resuming customization.
    experiences = state.get("experiences")
    if not experiences:
        experiences_dir = PROJECT_ROOT / "user/experience"
        experiences = "\n\n".join(
            f"# {path.relative_to(experiences_dir)}\n\n{path.read_text(encoding='utf-8')}"
            for path in sorted(experiences_dir.rglob("*.md")) if path.is_file()
        )

    pdf_path = RESUME_PDF_PATH
    resume_text = read_resume_pdf(pdf_path)
    if _USE_PROVIDED_RESUME:
        upload_path = browser_resume_path
        await append_run_event(state, runtime, node_name, "Using the supplied resume PDF for this application.")
    else:
        pdf_path = await _tailor_resume(state, runtime, job_details, resume_text, projects, experiences)
        resume_text = read_resume_pdf(pdf_path)
        upload_path = pdf_path

    details = job_details.model_dump() if hasattr(job_details, "model_dump") else (job_details or {})
    listing_url = state["job_url"]
    application_url = details.get("apply_url") or listing_url
    try:
        HttpUrl(application_url)
    except ValidationError:
        application_url = listing_url

    return {
        "submit_job_application_messages": [
            SystemMessage(content = load_prompt("apply_for_job/system.txt")),
            HumanMessage(content= load_prompt(
                "apply_for_job/user.txt",
                user_profile=json.dumps(state.get("user_profile")),
                resume_file_path=str(upload_path),
                job_details=json.dumps(job_details, default=str),
                customized_resume=resume_text,
                projects=json.dumps(projects, default=str),
                experiences=experiences,
            ))
        ],
        "resolve_application_url_messages": [
            SystemMessage(content=load_prompt("resolve_application_url/system.txt")),
            HumanMessage(content=load_prompt(
                "resolve_application_url/user.txt",
                job_url=application_url,
                listing_url=listing_url,
            )),
        ],
    }


async def _tailor_resume(state, runtime, job_details, resume_text, projects, experiences) -> Path:
    node_name = "customize_resume"
    started = time.perf_counter()
    await append_run_event(state, runtime, node_name, "Customizing your resume for this job.")
    log_node_stage(node_name, "Started — customizing resume")

    reference_resume_path = Path(
        state.get("reference_resume_path")
        or PROJECT_ROOT / "user/master_resume.tex"
    )
    if not reference_resume_path.is_file():
        raise FileNotFoundError(
            f"Resume LaTeX template not found: {reference_resume_path}"
        )

    template = reference_resume_path.read_text(encoding="utf-8")
    slots = resume_slots(template)
    job = f"{job_details.title or ''}\n{job_details.description or ''}"
    system_prompt = load_prompt("resume_customizer/system.txt")
    user_prompt = load_prompt(
        "resume_customizer/user.txt",
        descriptionText=job_details.description or "",
        resume_text=resume_text,
        projects=relevant_resume_evidence(projects, job),
        experiences=relevant_resume_evidence(experiences, job),
        title=job_details.title or "",
        companyName=job_details.companyName or "",
        slots=json.dumps([
            {"slot": number, "section": slot.label, "text": slot.text}
            for number, slot in enumerate(slots, start=1)
        ], ensure_ascii=False, separators=(",", ":")),
    )

    model = runtime.context.model
    resume_model_name = model.model_name
    model_options = {}
    if model.use_responses_api:
        if resume_model_name == "muse-spark-1.3-contributor":
            model_options["reasoning"] = {"effort": "minimal"}
        elif resume_model_name.startswith("deepseek-v4"):
            model_options["reasoning"] = {"effort": "none"}
    edit_model = model.with_structured_output(
        ResumeEdits,
        method="json_schema",
        strict=True,
        include_raw=True,
        extra_headers=opencode_session_headers(),
        **model_options,
    )
    model_started = time.perf_counter()
    logger.info("resume.prompt_ready", extra={
        "model": resume_model_name,
        "duration_ms": round((model_started - started) * 1000, 2),
        "input_chars": len(system_prompt) + len(user_prompt),
    })
    messages = [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
    output = None
    try:
        output = await await_with_progress(node_name, "Tailoring resume content", edit_model.ainvoke(messages))
    finally:
        logger.info("resume.model_finished", extra={
            "model": resume_model_name,
            "duration_ms": round((time.perf_counter() - model_started) * 1000, 2),
            "token_usage": getattr(output.get("raw"), "usage_metadata", None) if output else None,
        })
    if output["parsing_error"] or output["parsed"] is None:
        raise StructuredOutputError("The model did not return valid resume edits.")

    # Publish both files after the local render passes the page count check.
    company = safe_resume_filename_part(job_details.companyName or "Resume")
    title = safe_resume_filename_part(job_details.title or f"Job_{random.randint(1000, 9999)}")
    tex_path = PROJECT_ROOT / "resumes" / f"{company}_{title}/jaswanth_resume.tex"
    compile_started = time.perf_counter()
    try:
        _, pdf_path = await compile_tailored_resume(
            template, slots, output["parsed"].edits, tex_path, state.get("latex_engine", "xelatex")
        )
    finally:
        logger.info("resume.render_finished", extra={
            "duration_ms": round((time.perf_counter() - compile_started) * 1000, 2),
        })
    await append_run_event(
        state, runtime, node_name, "Customized resume PDF generated; ready for the application."
    )

    return pdf_path
