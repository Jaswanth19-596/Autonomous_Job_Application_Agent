"""State definition for the job-application workflow."""


from typing import Annotated, Literal
from langgraph.graph import add_messages
from langchain_core.messages import BaseMessage
from langgraph.graph.message import MessagesState

from models.schemas import JobDetailsModel


class MyState(MessagesState):
    submit_job_application_messages: Annotated[list[BaseMessage], add_messages] = []
    is_job_valid_messages: Annotated[list[dict], add_messages] = []
    extract_job_details_messages: Annotated[list[BaseMessage], add_messages] = []
    resolve_application_url_messages: Annotated[list[dict], add_messages] = []
    perform_login_messages: Annotated[list[dict], add_messages] = []
    verify_job_status_messages: Annotated[list[dict], add_messages] = []

    user_profile: dict = {}
    resume_data: str = ""
    resume_file_path: str = ""
    current_state: str = ""

    #user request phase output
    job_id: int = None
    job_url: str = ""
    user_node_decision: Literal["NEEDS_TOOLS", "CHAT", "APPLY_FOR_JOBS", "END"] = "CHAT"
    num_jobs_to_process: int = 0

    # application_queue: list[str] = list()
    # completed_jobs: Annotated[list[str], add] = []
    current_job: dict = None
    # has_next_job: bool = False

    #customize resume phase
    # Extraction returns a model; workbook saving replaces it with an enriched row.
    job_details: JobDetailsModel | dict[str, object] | None = None
    customized_resume_path: str = ""
    customized_resume: str = ""
    projects: str = ""
    experiences: str = ""
    reference_resume_path: str = ""
    cover_letter_path: str = ""
    cover_letter: str = ""
    reference_cover_letter_path: str = ""
    
    pending_jobs_path: str = ""
    applied_jobs_path: str = ""
    is_valid: bool = False
    actual_job_url: str = ""
    is_authenticated: bool = False
    application_status: Literal["Applied", "Not Applied"] = "Not Applied"
    application_messages: list[dict] = []
    tool_call_origin: str = ""

    timed_out_questions: list[str] = []

    # Human Review fields
    requires_human: bool = False
    human_intervention_reason: Literal["CAPTCHA", "QUESTION", "SECURITY", "OTHER"] | None = None
    question_scope: Literal["global", "employer", "job"] = "job"
    application_recovery_attempts: int = 0
    human_intervention_prompt: str | None = ""
    human_intervention_origin: str = ""
    human_response: str = ""

    # Application completed fields
    validation_phase : Literal["NEEDS_TOOLS", "ELIGIBLE", "NOT_ELIGIBLE", "END"] = "ELIGIBLE"
    extraction_phase: Literal["NEEDS_TOOLS", "COMPLETE"]
    verification_phase : Literal["NEEDS_TOOLS", "APPLIED", "NOT_APPLIED", "END"] = "NOT_APPLIED"
    resolution_phase : Literal["NEEDS_TOOLS", "REQUIRES_LOGIN", "SUCCESS", "FAILED"] = "FAILED"
    login_phase: Literal["NEEDS_TOOLS", "SUCCESS", "FAILED", "REQUIRES_HUMAN"] = "FAILED"
    login_return_node: Literal["resolve_application_url", "submit_job_application"] = None
    job_application_phase: Literal["NEEDS_TOOLS", "CONTINUE", "REQUIRES_LOGIN", "REQUIRES_HUMAN", "APPLIED", "NOT_APPLIED", "END"] = "NOT_APPLIED"

    is_applied: bool = False
    url_applied_on: str = ""
    reason_for_not_applying: str = ""
