import os
from pathlib import Path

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

resume_pdf_setting = config.get("resume", {}).get("pdf_path", "resume.pdf")
if not isinstance(resume_pdf_setting, str) or Path(resume_pdf_setting).suffix.lower() != ".pdf":
    raise ValueError("Set resume.pdf_path in config.yaml to a PDF filename or path.")
resume_path = Path(resume_pdf_setting)
if len(resume_path.parts) == 1:
    resume_path = Path("user") / resume_path
resume_pdf_path = (PROJECT_ROOT / resume_path).resolve()


class RabbitMQSettings(BaseModel):
    connection_url: str
    jobs_queue_name: str
    reach_out_queue_name: str
    exchange_name: str


class LLMModelSettings(BaseModel):
    model: str
    api_key: str = Field(repr=False)
    base_url: str
    default_headers: dict
    use_responses_api: bool
    timeout: float
    max_retries: int
    temperature: float


class DatabaseSettings(BaseModel):
    database_name: Path

    @property
    def database_path(self) -> Path:
        return PROJECT_ROOT / self.database_name


class ChromeSettings(BaseModel):
    ip_address: str
    port: int = Field(ge=1, le=65535)
    user_profile: str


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
)

rabbit_mq_settings = RabbitMQSettings.model_validate(config["rabbit_mq"])
database_settings = DatabaseSettings.model_validate(config["database"])
chrome_settings = ChromeSettings.model_validate(config["chrome"])
outreach_chrome_settings = ChromeSettings.model_validate(config["outreach_chrome"])
chat_settings = ChatSettings.model_validate(config["chat"])
workflow_settings = WorkflowSettings.model_validate(config["workflow"])
