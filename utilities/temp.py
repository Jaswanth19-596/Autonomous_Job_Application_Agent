from langchain_core.utils.function_calling import convert_to_openai_tool
from utilities.custom_tools import get_job_details
import json

print(
    json.dumps(
        convert_to_openai_tool(get_job_details),
        indent=2
    )
)