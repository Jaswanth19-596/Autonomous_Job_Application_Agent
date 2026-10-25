"""Local filesystem access for job workbooks."""

from contextlib import contextmanager
from functools import wraps
import inspect
from pathlib import Path


@contextmanager
def workbook_file(path: Path, *, write: bool = False):
    """Use the supplied local path directly for reads and writes."""
    yield Path(path)


def workbook_exists(path: Path) -> bool:
    return Path(path).is_file()


def with_workbook(parameter: str = "path", *, write: bool = False):
    """Normalize the local workbook path passed to a row operation."""
    def decorate(function):
        signature = inspect.signature(function)

        @wraps(function)
        def wrapped(*args, **kwargs):
            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            with workbook_file(bound.arguments[parameter], write=write) as local:
                bound.arguments[parameter] = local
                return function(*bound.args, **bound.kwargs)

        return wrapped
    return decorate
