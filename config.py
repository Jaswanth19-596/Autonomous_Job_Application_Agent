import os
from pathlib import Path, PurePosixPath

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent

with (PROJECT_ROOT / "config.yaml").open(encoding="utf-8") as f:
    config = yaml.safe_load(f)

with (PROJECT_ROOT / "jev_questions.yaml").open(encoding="utf-8") as f:
    jev_questions = yaml.safe_load(f)

filters = config["jobright"]["filters"]
search_url = config["jobright"]["search_url"]


resume_path = config["paths"]["resume_path"]

if not isinstance(resume_path, str):
    raise ValueError("Invalid resume path")

resume_pdf_path = (PROJECT_ROOT / resume_path).resolve()
# This path belongs to the remote Chromium container, not the Python worker.
browser_resume_path = PurePosixPath(
    os.getenv("BROWSER_RESUME_PATH", config["paths"]["browser_resume_path"])
)
if not browser_resume_path.is_absolute():
    raise ValueError("browser_resume_path must be an absolute path in Chromium")
user_profile_path = (PROJECT_ROOT / config["paths"]["user_profile_path"]).resolve()
langgraph_checkpoints_path = (PROJECT_ROOT / config["paths"]["langgraph_checkpoints_path"]).resolve()
database_url = os.environ["DATABASE_URL"]
database_path = (
    PROJECT_ROOT / database_url.removeprefix("sqlite:")
).resolve()

class RabbitMQSettings(BaseModel):
    connection_url: str
    jobs_queue_name: str
    reach_out_queue_name: str
    exchange_name: str
    retry_limit: int


class LLMModelSettings(BaseModel):
    model: str
    api_key: str = Field(repr=False)
    base_url: str
    default_headers: dict
    use_responses_api: bool
    timeout: float
    max_retries: int
    # temperature: float


class ChromeSettings(BaseModel):
    ip_address: str
    port: int = Field(ge=1, le=65535)
    user_profile: str
    retry_limit: int


class ChatSettings(BaseModel):
    user_id: int = Field(gt=0)
    max_steps: int = Field(gt=0)
    tool_timeout_seconds: float = Field(gt=0)


class WorkflowSettings(BaseModel):
    tool_timeout_seconds: float = Field(gt=0)
    human_input_timeout_seconds: float = Field(gt=0)
    jobright_timeout_seconds: float = Field(gt=0)


llm_model_settings = LLMModelSettings(
    **config["llm"],
    api_key=os.environ["OPENCODE_API_KEY"],
    base_url=os.environ["OPENCODE_BASE_URL"]
)

rabbit_mq_settings = RabbitMQSettings(
    **config["rabbit_mq"],
    connection_url = os.environ["RABBITMQ_CONNECTION_URL"]
)

chrome_settings = ChromeSettings(
    ip_address = os.environ["APPLY_CHROME_IP_ADDRESS"],
    port = os.environ["APPLY_CHROME_PORT"],
    **config['chrome']
)
# outreach_chrome_settings = ChromeSettings.model_validate(config["outreach_chrome"])

chat_settings = ChatSettings.model_validate(config["chat"])
workflow_settings = WorkflowSettings.model_validate(config["workflow"])
