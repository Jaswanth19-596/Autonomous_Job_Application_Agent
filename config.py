import yaml
from pydantic import BaseModel, Field
from dotenv import load_dotenv
import os
from pathlib import Path

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent

with (PROJECT_ROOT / "config.yaml").open(encoding="utf-8") as f:
    config = yaml.safe_load(f)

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
    temperature: int


llm_model_settings = LLMModelSettings(
    **config["llm"],
    api_key = os.environ["OPENCODE_API_KEY"]
)

rabbit_mq_settings = RabbitMQSettings(
    **config['rabbit_mq']
)
