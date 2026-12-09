"""Public compatibility exports for the workflow's node functions."""

import sys
from types import ModuleType

from workflow_nodes import application_nodes
from workflow_nodes import job_nodes
from workflow_nodes import tool_nodes
from workflow_nodes import user_nodes

from langgraph.types import Overwrite, interrupt

from workflow_nodes.application_nodes import (
    human_in_the_loop,
    perform_login,
    resolve_application_url,
    submit_job_application,
    update_job_status,
    verify_job_status,
    close_application_browser
)
from workflow_nodes.job_nodes import (
    customize_resume,
    extract_job_details,
    is_job_valid
)
from utilities.opencode import get_custom_structured_model
from utilities.text_cleaning import visible_response_text
from workflow_nodes.tool_nodes import tool_node
from workflow_nodes.user_nodes import (initialize_user_data)
from workflow_observability import await_with_progress


__all__ = [
    "Overwrite",
    "await_with_progress",
    "customize_resume",
    "extract_job_details",
    "get_custom_structured_model",
    "human_in_the_loop",
    "initialize_user_data",
    "interrupt",
    "is_job_valid",
    "perform_login",
    "resolve_application_url",
    "submit_job_application",
    "tool_node",
    "update_job_status",
    "verify_job_status",
    "close_application_browser",
    "visible_response_text",
]


class _NodesModule(ModuleType):
    _forwarded_attributes = {
        "await_with_progress": (application_nodes, job_nodes, tool_nodes, user_nodes),
        "get_custom_structured_model": (application_nodes, job_nodes, user_nodes),
        "interrupt": (application_nodes, user_nodes),
    }

    def __setattr__(self, name, value):
        for module in self._forwarded_attributes.get(name, ()):
            setattr(module, name, value)
        super().__setattr__(name, value)


sys.modules[__name__].__class__ = _NodesModule
