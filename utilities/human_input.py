"""Application policy for human-intervention timeouts; no terminal I/O."""


def timeout_update(state):
    """Try a question once per job; repeated/unresolvable requests skip the job."""
    origin = state.get("human_intervention_origin", "")
    question = state.get("human_intervention_prompt", "")
    key = f"{state.get('job_url', '')}|{origin}|{question.strip().casefold()}"
    attempted = list(state.get("timed_out_questions") or [])
    result = {
        "requires_human": False,
        "human_intervention_reason": "",
        "human_intervention_prompt": "",
    }
    if (state.get("human_intervention_reason") == "QUESTION"
            and origin in {"submit_job_application", "perform_login", "resolve_application_url"}
            and key not in attempted):
        result.update({
            "human_intervention_origin": origin,
            "timed_out_questions": [*attempted, key],
            f"{origin}_messages": [{"role": "user", "content": (
                f"No human response arrived within 60 seconds for: {question}\n"
                "Make your best reasonable inference using the profile, resume, saved answers, "
                "and job context, then continue the application. This is an automatic fallback, "
                "not a user-confirmed answer. Do not invent credentials or personal facts. "
                "If a required answer cannot be reasonably inferred, report the application "
                "as NOT_APPLIED with requires_human=false and explain the blocker so the "
                "workflow moves to the next job. Do not ask this question again."
            )}],
        })
    else:
        applied = state.get("is_applied") or state.get("job_application_phase") == "APPLIED"
        result.update({
            "human_intervention_origin": "update_job_status",
            "application_status": "Applied" if applied else "Not Applied",
            "is_applied": bool(applied),
            "reason_for_not_applying": f"Human input timed out after 60 seconds; moving to next job. {question}",
        })
    return result
