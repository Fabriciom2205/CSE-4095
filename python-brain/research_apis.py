"""Record external data requests made within the current research turn."""

from contextlib import contextmanager
from contextvars import ContextVar

_called_apis: ContextVar[set[str] | None] = ContextVar("called_research_apis", default=None)



@contextmanager
def capture_data_apis():
    names = set()
    token = _called_apis.set(names)
    try:
        yield names
    finally:
        _called_apis.reset(token)


def record_api_call(name: str) -> None:
    if (current := _called_apis.get()) is not None:
        current.add(name)
