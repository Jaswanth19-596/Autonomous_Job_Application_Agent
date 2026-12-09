"""Request identity for OpenCode Go inference calls."""

from langchain_core.runnables import RunnableConfig
from langchain_core.runnables.config import ensure_config

from models.schemas import (
    ApplicationResult,
    ApplicationUrlResolutionResult,
    ApplicationVerificationDecision,
    AuthenticationResult,
    JobDetailsModel,
    UserRequestDecision,
    ValidJobOrNotDecision,
)


def opencode_session_headers(config: RunnableConfig | None = None) -> dict[str, str]:
    """Use the current graph conversation ID, including after checkpoint resume.

    LangChain propagates the runnable config through task-local context, so
    concurrent conversations can share an HTTP client without sharing headers.
    Standalone callers must supply the same thread ID for each conversation.
    """
    thread_id = ensure_config(config)["configurable"].get("thread_id")
    session_id = str(thread_id) if thread_id is not None else ""
    if not session_id or any(not 33 <= ord(char) <= 126 for char in session_id):
        raise ValueError(
            "OpenCode Go requires a nonempty, printable ASCII thread_id without "
            "spaces in config['configurable']; reuse it for the conversation."
        )
    return {"x-opencode-session": session_id}


def bind_model_and_tools(model, tool_list, session_id):
    try:
        binded_model = model.bind_tools(tool_list, extra_headers={"x-opencode-session": session_id})
        return binded_model
    except Exception as e:
        print(f"Exception while binding the model : {str(e)}")
        raise


def _with_go_structured_output(
    model, schema, config: RunnableConfig | None = None, *, tool_choice: str = "required"
):
    """Use the requested tool selection mode for OpenCode Go."""
    return model.with_structured_output(
        schema,
        method="function_calling",
        tool_choice=tool_choice,
        extra_headers=opencode_session_headers(config),
    )


def get_custom_structured_model(model, model_type, config: RunnableConfig | None = None):
    if model_type == "job_application_model":
        return _with_go_structured_output(model, ApplicationResult, config)
    elif model_type == "user_request_model":
        return _with_go_structured_output(model, UserRequestDecision, config)
    elif model_type == "job_details_model":
        return _with_go_structured_output(model, JobDetailsModel, config, tool_choice="auto")
    elif model_type == "job_validation_model":
        return _with_go_structured_output(model, ValidJobOrNotDecision, config)
    elif model_type == "application_url_resolution_model":
        return _with_go_structured_output(model, ApplicationUrlResolutionResult, config)
    elif model_type == "authentication_model":
        return _with_go_structured_output(model, AuthenticationResult, config)
    elif model_type == "application_verification_model":
        return _with_go_structured_output(model, ApplicationVerificationDecision, config)
    else:
        return None
