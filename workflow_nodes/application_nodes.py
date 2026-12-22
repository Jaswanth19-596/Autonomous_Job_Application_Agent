"""Nodes for application URL resolution, login, submission, and completion."""

from workflow_observability import append_run_event

import asyncio
import json
import logging
from pathlib import Path

from langgraph.types import Overwrite, interrupt
from langgraph.errors import GraphInterrupt
from pydantic import ValidationError

from config import workflow_settings
from prompts import load_prompt
from utilities.terminal_progress import log_node_stage
from utilities.notifications import notify_human_input
from workflow_observability import await_with_progress, trace_node
from utilities.profile_memory import load_profile, question_context, recalled_answer, save_answer
from utilities.jev import JevTokenLimitExceededException, use_jev
from langchain_core.messages import SystemMessage, HumanMessage, ToolMessage, convert_to_messages
from custom_exceptions.exceptions import StructuredOutputError
from langgraph.runtime import Runtime
from utilities.contexts import AppContext
from utilities.custom_tools import get_perform_login_tools
from utilities.opencode import bind_model_and_tools, get_custom_structured_model
from langchain_core.runnables import RunnableConfig


logger = logging.getLogger(__name__)


@trace_node
async def resolve_application_url(state, runtime: Runtime[AppContext], config : RunnableConfig):
    """Resolve the selected job's application URL without authenticating it."""
    await append_run_event(state, runtime, "resolve_application_url", "Finding the application page.")
    node_name = "resolve_application_url"
    logger.info("RESOLVE_APPLICATION_URL.entered", extra = {"job_url": state.get("job_url")})

    tools = runtime.context.mcp_client.get_tools(['chrome'])
    model = runtime.context.model

    model_with_tools = bind_model_and_tools(model, tools, config['configurable']['thread_id'])
    structured_model = get_custom_structured_model(model, "application_url_resolution_model")
    # model_with_tools = model.bind_tools(tools)

    logger.debug("RESOLVE_APPLICATION_URL.models.loaded", extra = {"job_url": state.get("job_url")})

    messages = state.get("resolve_application_url_messages")

    is_authenticated = state.get("is_authenticated", False)

    if messages is None :
        logger.error(f"RESOLVE_APPLICATION_URL.messages.missing", extra = {"job_url": state.get("job_url")})
        raise ValueError("resolve_application_url_messages is missing")

    if len(messages) == 0:
        logger.error(f"RESOLVE_APPLICATION_URL.messages.empty", extra = {"job_url": state.get("job_url")})
        raise ValueError("resolve_application_url_messages is empty")

    response = await await_with_progress(
        node_name,
        "Agent is running the browser to resolving the application URL",
        model_with_tools.ainvoke(messages),
    )

    if response.tool_calls:
        logger.info(f"RESOLVE_APPLICATION_URL.tool_call", extra={"tool_calls": response.tool_calls, "job_url": state.get("job_url")})
        return {
            "resolution_phase": "NEEDS_TOOLS",
            "tool_call_origin": "resolve_application_url",
            "resolve_application_url_messages": [response],
        }

    logger.info("RESOLVE_APPLICATION_URL.no_tool_calls", extra = {"job_url": state.get("job_url")})

    structured_messages = [
        SystemMessage(content=load_prompt("resolve_application_url/structured_system.txt")),
        *messages[1:],
        response,
        HumanMessage(content="Based on the browsing evidence above, you MUST return the structured output. If the information in the browsing evidence is not enough, raise the UNKNOWN_ISSUE"),
    ]

    structured_response = None
    for attempt in range(3):
        logger.info(f"RESOLVE_APPLICATION_URL.structured_output.request", extra={"attempt": attempt, "job_url": state.get("job_url")})
        try:
            structured_response = await await_with_progress(
                node_name,
                "Agent is evaluating the resolved application URL",
                structured_model.ainvoke(structured_messages),
            )
            if structured_response is None:
                raise StructuredOutputError("No structured tool call was returned")
            break

        except StructuredOutputError as error:
            logger.warning(f"RESOLVE_APPLICATION_URL.structured_output.no_structured_output_tool_call", extra={"error": error, "job_url": state.get("job_url")})

            structured_messages.append(HumanMessage(content=(
                "No structured tool call was returned. "
                "Call the ApplicationUrlResolutionResult tool "
                "with the result as its arguments. "
                "Do not return the JSON as ordinary response text."
            )))
        except ValidationError as error:
            logger.warning(f"RESOLVE_APPLICATION_URL.structured_output.validation_failed", extra={"error": error, "job_url": state.get("job_url")})

            issues = "; ".join(
                f"{'.'.join(map(str, item['loc']))}: {item['msg']}"
                for item in error.errors(include_input=False, include_url=False)
            )
            structured_messages.append(HumanMessage(content=(
                f"The structured output failed validation: {issues}. "
                "Return a corrected result using the browsing evidence above. "
                "Call the ApplicationUrlResolutionResult tool "
                "with the result as its arguments. "
            )))


    if structured_response is None:
        logger.error(f"RESOLVE_APPLICATION_URL.structured_output.missing", extra={"job_url": state.get("job_url")})
        raise StructuredOutputError("Model didn't produce the structured output")

    logger.debug(f"RESOLVE_APPLICATION_URL.structured_output", extra={"structured_response": structured_response, "job_url": state.get("job_url")})

    result = structured_response.result
    await append_run_event(state, runtime, node_name, f"Application page resolution: {result.action}.")

    if result.action == "REQUIRES_LOGIN":
        logger.info(f"RESOLVE_APPLICATION_URL.requires_login", extra={"login_page_url": result.login_page_url, "job_url": state.get("job_url")})
        return {
            "resolution_phase": "REQUIRES_LOGIN",
            "actual_job_url": result.login_page_url,
            "login_return_node": "resolve_application_url",
            "perform_login_messages": [HumanMessage(content=f"The message from the previous node is: {result.login_message}\n")]
        }

    if result.action == "UNKNOWN_ISSUE":
        await append_run_event(state, runtime, node_name, f"Application page needs your help: {result.human_intervention_prompt}")
        logger.info("RESOLVE_APPLICATION_URL.unknown_issue", extra={"issue_page_url": result.issue_page_url, "job_url": state.get("job_url")})
        return {
            "resolution_phase": "FAILED",
            "actual_job_url": result.issue_page_url,
            "requires_human": True,
            "human_intervention_reason": result.human_intervention_reason,
            "human_intervention_prompt": result.human_intervention_prompt,
            "human_intervention_origin": "resolve_application_url",
        }

    # When the action is success
    logger.info("RESOLVE_APPLICATION_URL.success", extra={"actual_job_url": result.actual_job_url})
    return {
        "resolution_phase": "SUCCESS",
        "actual_job_url": result.actual_job_url,
        "submit_job_application_messages": [
            HumanMessage(content=f"The Actual Job URL is : {result.actual_job_url}\n")
        ],
        "perform_login_messages": [
            {
                "role": "user",
                "content": load_prompt("perform_login/user.txt", job_url=result.actual_job_url or state['job_url'], user_profile = state['user_profile'])
            }
        ]
    }



@trace_node
async def perform_login(state, runtime: Runtime[AppContext], config: RunnableConfig):
    """Authenticate the current application page, then return to its caller."""
    await append_run_event(state, runtime, "perform_login", "Signing in to the application site.")
    node_name = "perform_login"
    logger.info("PERFORM_LOGIN.started", extra={
        "actual_job_url": state.get("actual_job_url")
    })

    messages = state.get("perform_login_messages")

    if messages is None:
        logger.error("PERFORM_LOGIN.messages_missing", extra={
            "actual_job_url": state.get("actual_job_url")
        })
        raise ValueError("Messages are required for perform_login node")

    if len(messages) == 0:
        logger.error("PERFORM_LOGIN.messages_length_zero", extra={
            "actual_job_url": state.get("actual_job_url")
        })
        raise ValueError("Messages are required for perform_login node")

    latest = messages[-1]
    if (isinstance(latest, ToolMessage) and latest.name in {"login", "signup"}
            and latest.content == "verification_required"):
        await append_run_event(state, runtime, node_name, "Sign-in is waiting for a passcode.")
        return {
            "login_phase": "REQUIRES_HUMAN",
            "is_authenticated": False,
            "requires_human": True,
            "human_intervention_reason": "OTHER",
            "human_intervention_prompt": (
                "Enter the passcode in the open sign-in tab and submit the form. "
                "Reply when sign-in is complete. If sign-in fails, clear any remaining credential fields before replying."
            ),
            "human_intervention_origin": "perform_login",
        }

    tools = get_perform_login_tools(runtime.context.mcp_client)
    model = runtime.context.model

    model_with_tools = bind_model_and_tools(model, tools, config["configurable"]["thread_id"])
    structured_model = get_custom_structured_model(model, "authentication_model")
    # model_with_tools = model.bind_tools(tools)


    response = await await_with_progress(
        node_name,
        "Agent is using browser to handle sign-in",
        model_with_tools.ainvoke(messages),
    )

    if response.tool_calls:
        logger.debug("PERFORM_LOGIN.tool_calls", extra={
            "tool_calls": response.tool_calls
        })
        return {
            "login_phase": "NEEDS_TOOLS",
            "tool_call_origin": "perform_login",
            "perform_login_messages": [response],
        }

    logger.info("PERFORM_LOGIN.completed_logging_in")
    structured_messages = [
        SystemMessage(content=load_prompt("perform_login/structured_system.txt")),
        *messages[1:],
        response,
        HumanMessage(content="Based on the browsing evidence above, you MUST return the structured output evaluation now."),
    ]
    structured_response = None

    for i in range(3):
        try:
            structured_response = await await_with_progress(
                node_name,
                "Agent is evaluating next step",
                structured_model.ainvoke(structured_messages),
            )
            if structured_response is None:
                raise StructuredOutputError("No structured tool call was returned")
            break

        except StructuredOutputError as error:
            logger.warning("PERFORM_LOGIN.structured_output.no_structured_output_tool_call", extra={"error": error, "job_url": state.get("job_url")})
            structured_messages.append(HumanMessage(content=(
                "No structured tool call was returned. "
                "Call the AuthenticationResult tool with the result as its arguments. "
                "Do not return the JSON as ordinary response text."
            )))
        except ValidationError as error:
            logger.warning(f"PERFORM_LOGIN.structured_output.validation_failed", extra={"error": error, "job_url": state.get("job_url")})

            issues = "; ".join(
                f"{'.'.join(map(str, item['loc']))}: {item['msg']}"
                for item in error.errors(include_input=False, include_url=False)
            )
            structured_messages = [*structured_messages, {
                "role": "user",
                "content": (
                    f"The structured output failed validation: {issues}. "
                    "Return a corrected result using the browsing evidence above. "
                    "Call the AuthenticationResult tool with the result as its arguments."
                ),
            }]

    if structured_response is None:
        logger.error(f"PERFORM_LOGIN.structured_output.missing", extra={"job_url": state.get("job_url")})
        raise StructuredOutputError("Model didn't produce the structured output")

    if structured_response.is_logged_in:
        await append_run_event(state, runtime, node_name, "Sign-in succeeded; continuing the application.")

        logger.info("PERFORM_LOGIN.success", extra={
            "logged_in_url": structured_response.logged_in_url,
            "login_message": structured_response.message,
            "requires_human": structured_response.requires_human,
        })
        return {
            "login_phase": "SUCCESS",
            "actual_job_url": structured_response.logged_in_url,
            "is_authenticated": True,
            "requires_human": False,
            "resolve_application_url_messages": ([
                {
                "role": "user",
                "content": structured_response.message,
                }
            ] if state['login_return_node'] == 'resolve_application_url' else []),
            "submit_job_application_messages": ([
                HumanMessage(content=structured_response.message)
            ] if state['login_return_node'] == 'submit_job_application' else [])

            ,
            "perform_login_messages": [{
                "role": "user",
                "content": f"Login successfull {structured_response.logged_in_url}. Also I have updated the caller with the logged in url. "
                }
            ]
        }
    else:
        logger.info("PERFORM_LOGIN.requires_human", extra={
            "login_message": structured_response.message,
            "requires_human": structured_response.requires_human,
        })
        issue_msg = structured_response.message or "Login failed or requires human sign-in / verification."
        await append_run_event(state, runtime, node_name, f"Sign-in needs your help: {issue_msg}")
        return {
            "login_phase": "REQUIRES_HUMAN",
            "is_authenticated": False,
            "requires_human": True,
            "human_intervention_reason": "OTHER",
            "human_intervention_prompt": f"Encountered a login issue: {issue_msg}. Would you like to complete sign-in manually, or continue with the next application?",
            "human_intervention_origin": "perform_login",
        }


def remove_snapshots(messages, keep_last=2):
    PLACEHOLDER = "[Older page snapshot removed. Use the latest snapshot for current uids.]"
    snap_idx = [i for i, m in enumerate(messages)
                if m.type == "tool" and m.name == "take_snapshot"]
    stale = set(snap_idx[:-keep_last]) if keep_last else set(snap_idx)
    return [m.model_copy(update={"content": PLACEHOLDER}) if i in stale else m
            for i, m in enumerate(messages)]

@trace_node
async def submit_job_application(state, runtime: Runtime[AppContext], config: RunnableConfig):
    await append_run_event(state, runtime, "submit_job_application", "Completing the job application.")
    node_name = "submit_job_application"
    logger.info("SUBMIT_JOB_APPLICATION.started", extra={
        "job_url": state.get("actual_job_url")
    })

    # Converts messages into langchain message objects
    messages = convert_to_messages(state['submit_job_application_messages'])

    # Checkpoints may contain a prompt from before the current instructions changed.
    # Use the current instructions while preserving the saved dialogue.
    messages = [
        SystemMessage(content=load_prompt("apply_for_job/system.txt")),
        *[message for message in messages if message.type != "system"],
    ]

    redacted_messages = remove_snapshots(messages)

    tools = runtime.context.mcp_client.get_tools(['chrome', 'gmail'])
    model = runtime.context.model
    
    model_with_tools = bind_model_and_tools(model, tools, config['configurable']['thread_id'])
    structured_model = get_custom_structured_model(model, "job_application_model")

    response = await await_with_progress(
        node_name,
        "Agent is filling the job application",
        model_with_tools.ainvoke(redacted_messages),
    )

    models_reason_for_tool_call = response.text.strip()

    if models_reason_for_tool_call:
        log_node_stage(node_name, models_reason_for_tool_call)
        await append_run_event(state, runtime, node_name, models_reason_for_tool_call)

    if response.tool_calls:
        logger.debug("SUBMIT_JOB_APPLICATION.tool_calls", extra={
            "tool_calls": response.tool_calls
        })
        return {
            "job_application_phase": "NEEDS_TOOLS",
            "tool_call_origin": "submit_job_application",
            "submit_job_application_messages": [response],
        }

    logger.info("SUBMIT_JOB_APPLICATION.agent_decided_next_step")
    structured_messages = [
        SystemMessage(content=load_prompt("apply_for_job/structured_system.txt")),
        *redacted_messages[1:],
        response,
        HumanMessage(content="Based on the browsing evidence above, you MUST return the structured output evaluation now."),
    ]

    structured_response = None

    for i in range(3):
        try:
            structured_response = await await_with_progress(
                node_name,
                "Agent is evaluating next step",
                structured_model.ainvoke(structured_messages),
            )
            if structured_response is None:
                raise StructuredOutputError("No structured tool call was returned")
            break

        except StructuredOutputError as error:
            logger.warning("SUBMIT_JOB_APPLICATION.structured_output.no_structured_output_tool_call", extra={"error": error, "job_url": state.get("job_url")})
            structured_messages.append(HumanMessage(content=(
                "No structured tool call was returned. "
                "Call the ApplicationResult tool with the result as its arguments. "
                "Do not return the JSON as ordinary response text."
            )))
        except ValidationError as error:
            logger.warning(f"SUBMIT_JOB_APPLICATION.structured_output.validation_failed", extra={"error": error, "job_url": state.get("job_url")})

            issues = "; ".join(
                f"{'.'.join(map(str, item['loc']))}: {item['msg']}"
                for item in error.errors(include_input=False, include_url=False)
            )
            structured_messages.append(HumanMessage(content=(
                f"The structured output failed validation: {issues}. "
                "Return a corrected result using the browsing evidence above. "
                "Call the ApplicationResult tool with the result as its arguments."
            )))

    if structured_response is None:
        logger.error(f"SUBMIT_JOB_APPLICATION.structured_output.missing", extra={"job_url": state.get("job_url")})
        raise StructuredOutputError("Model didn't produce the structured output")

    logger.debug("SUBMIT_JOB_APPLICATION.structured_response")

    application_result = structured_response.decision

    outcome = {
        "APPLICATION_APPLIED": "Submission reported successful; verification is next.",
        "REQUIRES_LOGIN": "Application paused: sign-in is required.",
        "REQUIRES_HUMAN": "Application needs your help: " + str(getattr(application_result, "human_intervention_prompt", "")),
        "SKIP_JOB": "Application skipped: " + str(getattr(application_result, "reason", "")),
    }.get(application_result.action, "Application not submitted: " + str(getattr(application_result, "reason", "")))
    await append_run_event(state, runtime, node_name, outcome)

    if application_result.action == "APPLICATION_APPLIED":
        job_details = state.get("job_details") or {}
        if hasattr(job_details, "model_dump"):
            job_details = job_details.model_dump()
        logger.info("SUBMIT_JOB_APPLICATION.application_applied", extra={
            "url_applied_on": application_result.url_applied_on,
        })
        return {
            "job_application_phase": "APPLIED",
            "is_applied": True,
            "url_applied_on": application_result.url_applied_on,
            "requires_human": False,
            "human_intervention_reason": None,
            "human_intervention_prompt": "",
            "human_intervention_origin": "",
            "submit_job_application_messages": [response],
            "verify_job_status_messages": [
                SystemMessage(content=load_prompt("verify_application/system.txt")),
                HumanMessage(
                    content=load_prompt(
                        "verify_application/user.txt",
                        application_url=application_result.url_applied_on,
                        is_applied=True,
                        company_name=job_details.get('companyName') or '',
                        job_title=job_details.get('title') or ''
                    ))
            ]
        }

    if application_result.action == "REQUIRES_LOGIN":
        logger.info("SUBMIT_JOB_APPLICATION.requires_login", extra={
            "logged_in_url": application_result.login_page_url,
            "login_message": application_result.login_message,
        })
        return {
            "job_application_phase": "REQUIRES_LOGIN",
            "actual_job_url": application_result.login_page_url,
            "login_return_node": "submit_job_application",
            "perform_login_messages" : [HumanMessage(application_result.login_message)]

        }

    if application_result.action == "REQUIRES_HUMAN":
        logger.info("SUBMIT_JOB_APPLICATION.requires_human", extra={
            "human_intervention_reason": application_result.human_intervention_reason,
            "human_intervention_prompt": application_result.human_intervention_prompt,
            "human_intervention_origin": "submit_job_application",
        })
        return {
            "job_application_phase": "REQUIRES_HUMAN",
            "requires_human": True,
            "human_intervention_reason": application_result.human_intervention_reason,
            "human_intervention_prompt": application_result.human_intervention_prompt,
            "human_intervention_origin": "submit_job_application",
            "submit_job_application_messages": [response],
        }
    if application_result.action == "SKIP_JOB":
        logger.info("SUBMIT_JOB_APPLICATION.skip_job", extra={
            "reason": application_result.reason,
        })
        return {
            "job_application_phase": "NOT_APPLIED",
            "reason_for_not_applying": application_result.reason,
            "application_status": "Not Applied",
            "is_applied": False,
            "submit_job_application_messages": [response],
        }
    return {
        "job_application_phase": "NOT_APPLIED",
        "application_status": "Not Applied",
        "reason_for_not_applying": application_result.reason,
        "is_applied": False,
        "submit_job_application_messages": [response],
    }


@trace_node
async def verify_job_status(state, runtime: Runtime[AppContext], config: RunnableConfig):
    await append_run_event(state, runtime, "verify_job_status", "Checking whether the application was submitted.")
    node_name = "verify_job_status"
    logger.info("VERIFY_JOB_STATUS.started", extra={
        "job_url": state.get("actual_job_url")
    })

    model = runtime.context.model
    tools = runtime.context.mcp_client.get_tools(['chrome', 'gmail'])

    model_with_tools = bind_model_and_tools(model, tools, config["configurable"]["thread_id"])
    structured_model = get_custom_structured_model(model, "application_verification_model")

    messages = state["verify_job_status_messages"]

    response = await await_with_progress(
        node_name,
        "Agent is verifying the application success",
        model_with_tools.ainvoke(messages),
    )

    if response.tool_calls:
        logger.info("VERIFY_JOB_STATUS.tool_calls", extra={
            "tool_calls": response.tool_calls
        })
        return {
            "verification_phase": "NEEDS_TOOLS",
            "tool_call_origin": "verify_job_status",
            "verify_job_status_messages": [response],
        }

    logger.info("VERIFY_JOB_STATUS.agent_decided_next_step")
    structured_messages = [
        SystemMessage(content=load_prompt("verify_application/structured_system.txt")),
        *messages[1:],
        response,
        HumanMessage(content="Based on the page and Gmail evidence above, you MUST return the structured output evaluation now."),
    ]

    structured_response = None

    for i in range(3):
        try:
            structured_response = await await_with_progress(
                node_name,
                "Agent is evaluating next step",
                structured_model.ainvoke(structured_messages),
            )
            if structured_response is None:
                raise StructuredOutputError("No structured tool call was returned")
            break

        except StructuredOutputError as error:
            logger.warning("VERIFY_JOB_STATUS.structured_output.no_structured_output_tool_call", extra={"error": error, "job_url": state.get("job_url")})
            structured_messages.append(HumanMessage(content=(
                "No structured tool call was returned. "
                "Call the ApplicationVerificationDecision tool with the result as its arguments. "
                "Do not return the JSON as ordinary response text."
            )))
        except ValidationError as error:
            logger.warning(f"VERIFY_JOB_STATUS.structured_output.validation_failed", extra={"error": error, "job_url": state.get("job_url")})

            issues = "; ".join(
                f"{'.'.join(map(str, item['loc']))}: {item['msg']}"
                for item in error.errors(include_input=False, include_url=False)
            )
            structured_messages = [*structured_messages, {
                "role": "user",
                "content": (
                    f"The structured output failed validation: {issues}. "
                    "Return a corrected result using the browsing evidence above. "
                    "Call the ApplicationVerificationDecision tool with the result as its arguments."
                ),
            }]

    if structured_response is None:
        logger.error(f"VERIFY_JOB_STATUS.structured_output.missing", extra={"job_url": state.get("job_url")})
        raise StructuredOutputError("Model didn't produce the structured output")


    logger.debug("VERIFY_JOB_STATUS.structured_response", extra={
        "structured_response": structured_response
    })

    verification_decision = structured_response.decision
    job_details = state.get("job_details") or {}
    if hasattr(job_details, "model_dump"):
        job_details = job_details.model_dump()
    is_applied = verification_decision.action == "Applied"
    await append_run_event(state, runtime, node_name,
        f"Application verified as applied. Evidence: {verification_decision.evidence_source}"
        if is_applied else f"Application not applied: {verification_decision.reason_for_not_applied}")
    logger.info("VERIFY_JOB_STATUS.verification_decision", extra={
        "is_applied": is_applied,
        "application_status": verification_decision.action,
        "reason_for_not_applying": verification_decision.reason_for_not_applied if not is_applied else "",
    })
    return {
        "verification_phase": (
            "APPLIED"
            if is_applied
            else "NOT_APPLIED"
        ),
        "application_status": verification_decision.action,
        "is_applied": is_applied,
        "reason_for_not_applying": (
            verification_decision.reason_for_not_applied
            if not is_applied
            else None
        ),
        "verify_job_status_messages": [response],
        "messages": [{
            'role': 'user',
            "content": f"""The job {job_details.get('title') or ''}{state.get("job_url")} has been {verification_decision.action}.
            And the status message is {verification_decision.evidence_source if is_applied else verification_decision.reason_for_not_applied}
            """
        }]
    }


from langgraph.types import Overwrite

# 'pending',
# 'applied',
# 'rejected',
# 'not_eligible',
# 'error'

@trace_node
async def update_job_status(state, runtime: Runtime[AppContext]):
    """Persist the final application status and record its outcome."""
    await append_run_event(state, runtime, "update_job_status", "Saving the application outcome.")

    repo = runtime.context.job_applications_repo
    user_id = runtime.context.user_id

    from workflow_observability import finish_application_tracking
    
    # If the job itself is invalid
    if state['validation_phase'] == "NOT_ELIGIBLE":
        logger.info("UPDATE_JOB_STATUS.job_is_not_eligible", extra={
            "job_url": state.get("job_url")
        })

        reason = state.get("reason_for_not_applying") or "No eligibility reason supplied."
        await repo.update_job_status(state['job_id'], user_id, 'not_eligible', reason)
        await append_run_event(state, runtime, "update_job_status", f"Saved outcome: not eligible. Reason: {reason}")

        return {
            "completed_jobs": [state["job_url"]],
            "application_status": "Not Applied",
            **finish_application_tracking(state, "Not Applied"),
        }

    job_id = state['job_id']

    node_name = "update_job_status"
    logger.info("UPDATE_JOB_STATUS.started", extra={
        "job_id": job_id
    })


    # If the job is valid, but applying is unsuccessful
    job_details = state.get("job_details")
    reason_for_not_applying = state.get("reason_for_not_applying")

    application_status = state.get("application_status")
    logger.info("UPDATE_JOB_STATUS.job_id_application_status", extra={
        "job_id": job_id,
        "application_status": application_status,
        "reason_for_not_applying": reason_for_not_applying
    })

    if application_status == "Applied":
        await repo.update_job_status(job_id, user_id, 'applied')
        await append_run_event(state, runtime, node_name, "Saved outcome: applied successfully.")
    else:
        reason = reason_for_not_applying or "Application was not completed."
        await repo.update_job_status(job_id, user_id, 'rejected', reason)
        await append_run_event(state, runtime, node_name, f"Saved outcome: rejected/skipped by the agent (not an employer rejection). Reason: {reason}")

    logger.info("UPDATE_JOB_STATUS.completed", extra={
        "job_url": state.get("job_url")
    })
    return {
        "timed_out_questions": [],
        "application_status": application_status,
        "submit_job_application_messages": Overwrite([]),
        "is_job_valid_messages": Overwrite([]),
        "resolve_application_url_messages": Overwrite([]),
        "perform_login_messages": Overwrite([]),
        "verify_job_status_messages": Overwrite([]),
        "is_applied": False,
        "application_status": "Not Applied",
        "requires_human": False,
        "human_intervention_reason": "",
        "human_intervention_prompt": "",
        "verification_phase": "NOT_APPLIED",
        "submit_job_application_messages": Overwrite([]),
        "is_job_valid_messages": Overwrite([]),
        "resolve_application_url_messages": Overwrite([]),
        "perform_login_messages": Overwrite([]),
        "verify_job_status_messages": Overwrite([]),
    }


@trace_node
async def human_in_the_loop(state, runtime: Runtime[AppContext]):
    """Handles human intervention for CAPTCHA or other issues.

    Returns:
        dict: Next step in the workflow.
    """
    await append_run_event(state, runtime, "human_in_the_loop", "Waiting for your input to continue the application.")
    # Logging
    node_name = "human_in_the_loop"
    log_node_stage(node_name, "Started — human intervention")

    try:
        user_input = interrupt({
            "prompt": f"{state['human_intervention_prompt']}",
            "reason": f"{state['human_intervention_reason']}",
            "timeout_seconds": workflow_settings.human_input_timeout_seconds,
        })
    except GraphInterrupt:
        # Resuming returns from interrupt instead, so it does not notify again.
        await asyncio.to_thread(notify_human_input, str(state['human_intervention_prompt']))
        raise

    if isinstance(user_input, dict) and user_input.get("human_input_timed_out") is True:
        await append_run_event(state, runtime, node_name, "Human input timed out; continuing through the recovery flow.")
        from utilities.human_input import timeout_update
        return {**timeout_update(state)}

    origin = state["human_intervention_origin"]
    try:
        jev_response = await await_with_progress(
            node_name,
            "Jev is choosing the next step",
            asyncio.to_thread(
                use_jev,
                json.dumps({
                    "human_intervention_origin": origin,
                    "human_intervention_reason": state.get("human_intervention_reason"),
                    "human_intervention_prompt": state.get("human_intervention_prompt"),
                    "human_response": str(user_input),
                    "is_applied": state.get("is_applied", False),
                    "application_status": state.get("application_status"),
                }),
                questions={
                    "next_step": {
                        "type": "choice",
                        "instructions": (
                            "Choose the workflow outcome from the human's latest response. "
                            "Use the intervention prompt and origin only as context. Classify "
                            "the response by meaning, not by matching predefined words."
                        ),
                        "criteria": {
                            "RETRY_CURRENT_STEP": (
                                "The human supplied the requested answer, completed the manual "
                                "action, wants the interrupted step retried, or did not clearly "
                                "ask to stop processing this job."
                            ),
                            "MARK_NOT_APPLIED": (
                                "The human clearly wants to skip, cancel, abandon, or move past "
                                "this job, and does not say the application was submitted."
                            ),
                            "MARK_APPLIED": (
                                "The human clearly confirms that this job application was "
                                "successfully submitted or should be recorded as applied."
                            ),
                        },
                    },
                },
            ),
        )
        next_step = jev_response["next_step"]["choice"]
        if next_step not in {
            "RETRY_CURRENT_STEP",
            "MARK_NOT_APPLIED",
            "MARK_APPLIED",
        }:
            raise ValueError("Unexpected Jev human-intervention decision")
    except JevTokenLimitExceededException:
        logger.exception("Jev human-intervention classification exceeded its token limit")
        next_step = "RETRY_CURRENT_STEP"
    except Exception:
        logger.exception("Jev human-intervention classification failed")
        next_step = "RETRY_CURRENT_STEP"

    if next_step != "RETRY_CURRENT_STEP":
        applied = next_step == "MARK_APPLIED"
        await append_run_event(state, runtime, "human_in_the_loop",
            "User confirmed the application was submitted." if applied else "User chose to skip this application.")
        return {
            "human_intervention_origin": "update_job_status",
            "application_status": "Applied" if applied else "Not Applied",
            "is_applied": applied,
            "reason_for_not_applying": (
                "" if applied else f"Human chose not to continue: {user_input}"
            ),
            "requires_human": False,
            "human_intervention_reason": "",
            "human_intervention_prompt": "",
        }

    await append_run_event(state, runtime, "human_in_the_loop", f"User input received; resuming {origin}.")
    if origin == "submit_job_application":
        profile = load_profile()
        if state.get("human_intervention_reason") == "QUESTION":
            scope = state.get("question_scope", "job")
            profile = save_answer(
                state["human_intervention_prompt"], user_input, scope,
                question_context(state, scope),
            )
        return {
            "user_profile": profile,
            "application_recovery_attempts": 0,
            "submit_job_application_messages": [HumanMessage(content=user_input)],
            "requires_human": False,
            "human_intervention_reason": "",
            "human_intervention_prompt": "",
        }

    elif origin == "perform_login":
        return {
            "perform_login_messages": [HumanMessage(content=user_input)],
            "requires_human": False,
            "human_intervention_reason": "",
            "human_intervention_prompt": "",
        }

    elif origin == "resolve_application_url":
        return {
            "resolve_application_url_messages": [HumanMessage(content=user_input)],
            "requires_human": False,
            "human_intervention_reason": "",
            "human_intervention_prompt": "",
        }

    else:
        return {
            "requires_human": False,
            "human_intervention_reason": "",
            "human_intervention_prompt": "",
        }
