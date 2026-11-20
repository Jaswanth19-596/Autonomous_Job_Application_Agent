import yaml
from pydantic import BaseModel, Field
from dotenv import load_dotenv
import os

load_dotenv()

with open("config.yaml") as f:
    config = yaml.safe_load(f)

filters = config["jobright"]["filters"]
search_url = config["jobright"]["search_url"]



class LLMModel(BaseModel):
    model: str
    api_key: str = Field(repr=False)
    base_url: str
    default_headers: dict
    use_responses_api: bool
    timeout: float
    max_retries: int
    temperature: int


llmModel = LLMModel(
    **config["llm"],
    api_key = os.environ["OPENCODE_API_KEY"]
)