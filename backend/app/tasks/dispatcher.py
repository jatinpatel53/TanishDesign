"""Background work goes through this adapter so domain code never imports Google SDKs.

- inline: runs the handler in-process (local dev and tests).
- cloud_tasks: enqueues an HTTP task to the API's /internal/tasks/<name> endpoint,
  authenticated with an OIDC token. Implemented when the first background task lands.
Long-running work (engineering batches, exports) runs as Cloud Run Jobs instead.
"""

from collections.abc import Callable
from typing import Any, Protocol

from app.core.config import Settings

TaskHandler = Callable[[dict[str, Any]], None]
_HANDLERS: dict[str, TaskHandler] = {}


def task(name: str) -> Callable[[TaskHandler], TaskHandler]:
    def register(fn: TaskHandler) -> TaskHandler:
        if name in _HANDLERS:
            raise ValueError(f"duplicate task name: {name}")
        _HANDLERS[name] = fn
        return fn

    return register


class TaskDispatcher(Protocol):
    def enqueue(self, name: str, payload: dict[str, Any], *, organization_id: str) -> None: ...


class InlineDispatcher:
    def enqueue(self, name: str, payload: dict[str, Any], *, organization_id: str) -> None:
        # Tasks always carry tenant identity; handlers must re-check authorization.
        _HANDLERS[name]({**payload, "organization_id": organization_id})


def build_dispatcher(settings: Settings) -> TaskDispatcher:
    if settings.tasks_backend == "inline":
        return InlineDispatcher()
    raise NotImplementedError("Cloud Tasks dispatcher is not implemented yet")
