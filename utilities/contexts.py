
from dataclasses import dataclass
from db.repositories.database_repository import DatabaseRepository
from db.repositories.job_applications_repository import JobApplicationsRepository
from mcp_connection.mcp_client import MCPClient
from langchain_openai import ChatOpenAI

@dataclass
class AppContext:
    database_repo: DatabaseRepository
    job_applications_repo: JobApplicationsRepository
    mcp_client: MCPClient
    model: ChatOpenAI
    user_id: int



@dataclass
class OutreachWorkflowContext:
    mcp_client: MCPClient
    model: ChatOpenAI
    tools_by_name: dict