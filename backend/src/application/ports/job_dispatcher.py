"""Port for enqueueing background work without coupling use cases to Celery or AWS."""

from abc import ABC, abstractmethod
from typing import Any


class JobDispatcher(ABC):
    @abstractmethod
    def enqueue(self, task_name: str, *args: Any, task_id: str | None = None,
                queue: str | None = None, expires: int | None = None, **kwargs: Any) -> Any:
        """Publish a task. Adapters must preserve the task ID and arguments."""
