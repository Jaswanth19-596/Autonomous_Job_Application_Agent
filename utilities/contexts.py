
from dataclasses import dataclass
from utilities.database_repository import DatabaseRepository

@dataclass
class AppContext:
    repo: DatabaseRepository