"""State definition for the job-application workflow."""

from typing import Annotated, Literal, Required, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph import add_messages

from models.schemas import JobDetailsModel


class MyState(TypedDict, total=False):
    job_id: Required[int]
    job_url: Required[str]
    job_details: JobDetailsModel | dict[str, object] | None
    actual_job_url: str

    user_profile: dict
    projects: str
    experiences: str
    reference_resume_path: str

    is_job_valid_messages: Annotated[list[BaseMessage], add_messages]
    extract_job_details_messages: Annotated[list[BaseMessage], add_messages]
    resolve_application_url_messages: Annotated[list[BaseMessage], add_messages]
    perform_login_messages: Annotated[list[BaseMessage], add_messages]
    submit_job_application_messages: Annotated[list[BaseMessage], add_messages]
    verify_job_status_messages: Annotated[list[BaseMessage], add_messages]
    tool_call_origin: str

    validation_phase: Literal["NEEDS_TOOLS", "ELIGIBLE", "NOT_ELIGIBLE"]
    extraction_phase: Literal["NEEDS_TOOLS", "COMPLETE"]
    resolution_phase: Literal["NEEDS_TOOLS", "REQUIRES_LOGIN", "SUCCESS", "NEEDS_HUMAN"]
    login_phase: Literal["NEEDS_TOOLS", "SUCCESS", "FAILED", "REQUIRES_HUMAN"]
    login_return_node: Literal["resolve_application_url", "submit_job_application"]
    is_authenticated: bool
    job_application_phase: Literal["NEEDS_TOOLS", "REQUIRES_LOGIN", "REQUIRES_HUMAN", "APPLIED", "NOT_APPLIED"]
    verification_phase: Literal["NEEDS_TOOLS", "APPLIED", "NOT_APPLIED", "FAILED"]

    requires_human: bool
    human_intervention_reason: Literal["CAPTCHA", "QUESTION", "SECURITY", "OTHER", ""] | None
    human_intervention_prompt: str
    human_intervention_origin: str
    question_scope: Literal["global", "employer", "job"]
    timed_out_questions: list[str]

    is_applied: bool
    application_status: Literal["Applied", "Not Applied"]
    reason_for_not_applying: str | None
