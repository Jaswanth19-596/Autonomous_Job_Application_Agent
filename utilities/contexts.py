
from dataclasses import dataclass
from db.repositories.database_repository import DatabaseRepository
from db.repositories.job_applications_repository import JobApplicationsRepository

@dataclass
class AppContext:
    database_repo: DatabaseRepository
    job_applications_repo: JobApplicationsRepository