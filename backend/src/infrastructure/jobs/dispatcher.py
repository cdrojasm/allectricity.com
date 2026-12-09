"""Runtime-selected background job dispatcher.

Local development keeps Celery + Redis. AWS uses SQS envelopes consumed by
``entrypoint.aws.sqs_worker``. AWS SDK imports stay lazy so local startup does
not require credentials or boto3.
"""

import json
import os
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any
from uuid import uuid4

from src.application.ports.job_dispatcher import JobDispatcher
from src.infrastructure.jobs.queue_mapping import TASK_QUEUES, queue_for

MESSAGE_VERSION = 1


class CeleryJobDispatcher(JobDispatcher):
    def enqueue(self, task_name: str, *args: Any, task_id: str | None = None,
                queue: str | None = None, expires: int | None = None, **kwargs: Any):
        # Importing tasks registers the Celery task catalog and is intentionally
        # delayed until an enqueue is requested.
        from src.infrastructure.entrypoint.worker.tasks import celery_app

        task = celery_app.tasks.get(task_name)
        if task is None:
            options = {"args": list(args), "kwargs": kwargs, "queue": queue_for(task_name, queue)}
            if task_id:
                options["task_id"] = task_id
            if expires is not None:
                options["expires"] = expires
            return celery_app.send_task(task_name, **options)
        if task_id is None and queue is None and expires is None:
            return task.delay(*args, **kwargs)
        options = {"args": list(args)}
        if kwargs:
            options["kwargs"] = kwargs
        if task_id is not None:
            options["task_id"] = task_id
        if queue is not None:
            options["queue"] = queue_for(task_name, queue)
        if expires is not None:
            options["expires"] = expires
        return task.apply_async(**options)


class SQSJobDispatcher(JobDispatcher):
    def __init__(self, *, client=None, queue_urls: dict[str, str] | None = None,
                 region: str | None = None):
        self._client = client
        self._queue_urls = queue_urls
        self._region = region or os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")

    @property
    def client(self):
        if self._client is None:
            try:
                import boto3
            except ImportError as exc:
                raise RuntimeError("Install the AWS runtime dependencies to enqueue SQS jobs") from exc
            self._client = boto3.client("sqs", region_name=self._region)
        return self._client

    @property
    def queue_urls(self):
        if self._queue_urls is None:
            queues = {queue_for(name) for name in TASK_QUEUES}
            self._queue_urls = {}
            for queue in queues | {"default"}:
                value = os.getenv(f"SPAT_SQS_QUEUE_URL_{queue.upper()}")
                if value:
                    self._queue_urls[queue] = value
        return self._queue_urls

    def enqueue(self, task_name: str, *args: Any, task_id: str | None = None,
                queue: str | None = None, expires: int | None = None, **kwargs: Any):
        logical_queue = queue_for(task_name, queue)
        queue_url = self.queue_urls.get(logical_queue)
        if not queue_url:
            raise RuntimeError(f"SQS queue URL is not configured for logical queue '{logical_queue}'")
        now = datetime.now(timezone.utc)
        if isinstance(expires, (int, float)):
            expires_at = datetime.fromtimestamp(now.timestamp() + expires, timezone.utc)
        elif isinstance(expires, datetime):
            expires_at = expires if expires.tzinfo else expires.replace(tzinfo=timezone.utc)
        else:
            expires_at = None
        message = {
            "version": MESSAGE_VERSION,
            "task_name": task_name,
            "args": list(args),
            "kwargs": kwargs,
            "task_id": task_id or str(uuid4()),
            "queue": logical_queue,
            "created_at": now.isoformat(),
            "expires_at": expires_at.isoformat() if expires_at else None,
        }
        response = self.client.send_message(QueueUrl=queue_url,
                                            MessageBody=json.dumps(message, separators=(",", ":"),
                                                                   ensure_ascii=False))
        return response


@lru_cache(maxsize=1)
def get_job_dispatcher() -> JobDispatcher:
    runtime = os.getenv("SPAT_RUNTIME", "local").strip().lower()
    if runtime in {"local", "test"}:
        return CeleryJobDispatcher()
    if runtime == "aws":
        return SQSJobDispatcher()
    raise ValueError("SPAT_RUNTIME must be 'local', 'test', or 'aws'")


def dispatch_task(task_name: str, *args: Any, task_id: str | None = None,
                  queue: str | None = None, expires: int | None = None, **kwargs: Any):
    """Convenience adapter used by entrypoints until dispatcher is added to Services."""
    return get_job_dispatcher().enqueue(task_name, *args, task_id=task_id,
                                        queue=queue, expires=expires, **kwargs)


def revoke_task(task_id: str, *, terminate: bool = False, signal: str | None = None) -> bool:
    """Best-effort local revoke; AWS jobs use persisted cancellation state instead."""
    if os.getenv("SPAT_RUNTIME", "local").strip().lower() in {"local", "test"}:
        from src.infrastructure.entrypoint.worker.tasks import celery_app

        celery_app.control.revoke(task_id, terminate=terminate, signal=signal)
        return True
    return False
