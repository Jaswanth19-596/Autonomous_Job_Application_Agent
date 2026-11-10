from langchain_core.messages import HumanMessage, AIMessage, ToolMessage

BIG = "## Latest page snapshot\n" + "uid=1_1 button \"x\"\n" * 500

def make_history():
    return [
        HumanMessage(content="Apply to this job"),
        AIMessage(content="", tool_calls=[{"name": "take_snapshot", "args": {}, "id": "c1"}]),
        ToolMessage(content=BIG, name="take_snapshot", tool_call_id="c1"),
        AIMessage(content="", tool_calls=[{"name": "click", "args": {"uid": "1_1"}, "id": "c2"}]),
        ToolMessage(content="Successfully clicked on the element", name="click", tool_call_id="c2"),
        AIMessage(content="", tool_calls=[{"name": "take_snapshot", "args": {}, "id": "c3"}]),
        ToolMessage(content=BIG + "NEW", name="take_snapshot", tool_call_id="c3"),
    ]


def remove_snapshots(messages):

    for message in messages:
        if message.type == 'tool' and message.name == "take_snapshot":
            message.content = "OLD_SNAPSHOT"

messages = make_history()

remove_snapshots(messages)