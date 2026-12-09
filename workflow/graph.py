
from langgraph.graph import StateGraph
from utilities.contexts import AppContext
from langgraph.graph import START, END
from nodes import (
    extract_job_details,
    initialize_user_data,
    resolve_application_url,
    perform_login,
    submit_job_application,
    update_job_status,
    is_job_valid,
    tool_node,
    verify_job_status,
    human_in_the_loop,
    customize_resume,
    close_application_browser
)
from utilities.routing import (
    submit_application_decision,
    route_after_validation,
    route_after_resolving_url,
    route_after_login,
    route_after_verification
)
from workflow.my_state import MyState


def build_graph()-> StateGraph:
    
    # Initializing the graph
    graph = StateGraph(MyState, context_schema=AppContext)

    # Creating the nodes
    graph.add_node(initialize_user_data)
    graph.add_node(extract_job_details)
    graph.add_node(is_job_valid)
    graph.add_node(resolve_application_url)
    graph.add_node(perform_login)
    graph.add_node(submit_job_application)
    graph.add_node(update_job_status)
    graph.add_node(verify_job_status)
    graph.add_node("tool_node", tool_node)
    graph.add_node(human_in_the_loop)
    graph.add_node(customize_resume)
    graph.add_node(close_application_browser)


    # Adding edges
    graph.add_edge(START, "initialize_user_data")
    graph.add_edge("initialize_user_data", "is_job_valid")

    graph.add_conditional_edges(
        "perform_login",
        route_after_login
    )
    graph.add_conditional_edges(
        "is_job_valid",
        route_after_validation
    )

    graph.add_conditional_edges(
        "extract_job_details",
        lambda state: state["extraction_phase"],
        {"NEEDS_TOOLS": "tool_node", "COMPLETE": "customize_resume"},
    )
    graph.add_edge("customize_resume" , "resolve_application_url")
    graph.add_conditional_edges(
        "resolve_application_url",
        route_after_resolving_url
    )
    graph.add_edge("update_job_status", "close_application_browser")
    graph.add_edge("close_application_browser", END)


    graph.add_conditional_edges(
        "submit_job_application",
        submit_application_decision
    )

    graph.add_conditional_edges(    
        "verify_job_status",
        route_after_verification
    )

    graph.add_conditional_edges(
        "tool_node",
        lambda state: state["tool_call_origin"],
        {
            "is_job_valid": "is_job_valid",
            "extract_job_details": "extract_job_details",
            "resolve_application_url": "resolve_application_url",
            "perform_login": "perform_login",
            "submit_job_application": "submit_job_application",
            "verify_job_status": "verify_job_status",
        },
    )

    graph.add_conditional_edges("human_in_the_loop", lambda state: state.get("human_intervention_origin") or "update_job_status", {
        "submit_job_application": "submit_job_application",
        "resolve_application_url": "resolve_application_url",
        "perform_login": "perform_login",
        "update_job_status": "update_job_status",
    })

    return graph


