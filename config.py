import yaml
from pydantic import BaseModel, Field
from dotenv import load_dotenv
import os

load_dotenv()

with open("config.yaml") as f:
    config = yaml.safe_load(f)

filters = config["jobright"]["filters"]
search_url = config["jobright"]["search_url"]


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