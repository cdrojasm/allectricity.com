"""SQS event-source handler for task envelopes published by ``SQSJobDispatcher``.

SQS is at-least-once. Existing jobs must remain state-guarded/idempotent; this
handler reports failed records individually so successful siblings are not
retried with them.
"""

import importlib
import json
import logging
import os
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def _load_app_secrets():
    """Load application configuration from Secrets Manager at cold start."""
    secret_arn = os.environ.get("SPAT_APP_SECRETS_ARN")
    if not secret_arn:
        raise RuntimeError("SPAT_APP_SECRETS_ARN must identify the application secret")

    import boto3

    response = boto3.client("secretsmanager", region_name=os.getenv("AWS_REGION")).get_secret_value(
        SecretId=secret_arn
    )
    secret_string = response.get("SecretString")
    if not secret_string:
        raise RuntimeError("The application secret must contain a JSON SecretString")
    try:
        values = json.loads(secret_string)
    except json.JSONDecodeError as exc:
        raise RuntimeError("The application secret must contain a JSON object") from exc
    if not isinstance(values, dict) or any(not isinstance(key, str) for key in values):
        raise RuntimeError("The application secret must contain a JSON object")

    reserved = {"AWS_REGION", "AWS_DEFAULT_REGION", "SPAT_RUNTIME", "SPAT_APP_SECRETS_ARN"}
    for key, value in values.items():
        if key in reserved:
            raise RuntimeError("The application secret cannot override Lambda runtime settings")
        if not isinstance(value, str):
            raise RuntimeError("All application secret values must be strings")
        os.environ.setdefault(key, value)


if os.getenv("SPAT_RUNTIME") == "aws":
    _load_app_secrets()


def _parse_message(record: dict) -> dict:
    body = json.loads(record.get("body") or "")
    if not isinstance(body, dict) or body.get("version") != 1:
        raise ValueError("unsupported job envelope")
    if (not isinstance(body.get("task_name"), str) or not body["task_name"]
            or not isinstance(body.get("args", []), list)
            or not isinstance(body.get("kwargs", {}), dict)
            or not isinstance(body.get("task_id"), str) or not body["task_id"]):
        raise ValueError("invalid job envelope")
    return body


def _expired(message: dict, now: datetime | None = None) -> bool:
    value = message.get("expires_at")
    if not value:
        return False
    expires_at = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at <= (now or datetime.now(timezone.utc))


def _run_task(task_name: str, args: list, kwargs: dict):
    # Importing the module registers the same task implementations used locally;
    # the Lambda never starts a Celery worker or requires a Redis connection.
    tasks_module = importlib.import_module("src.infrastructure.entrypoint.worker.tasks")
    task = tasks_module.celery_app.tasks.get(task_name)
    if task is None:
        raise LookupError("unknown task")
    return task.run(*args, **kwargs)


def lambda_handler(event, _context):
    """Process one SQS event batch and return Lambda's partial-batch response."""
    if event.get("source") == "allectricity.lambda.prewarm":
        return {"batchItemFailures": []}

    failures = []
    for record in event.get("Records", []):
        message_id = record.get("messageId")
        try:
            message = _parse_message(record)
            if _expired(message):
                logger.info("Discarding expired task id=%s", message["task_id"])
                continue
            _run_task(message["task_name"], message.get("args", []), message.get("kwargs", {}))
        except Exception as exc:
            # Do not log SQS bodies or exception strings; either can contain input data.
            logger.error("SQS task failed id=%s type=%s", message_id, type(exc).__name__)
            if message_id:
                failures.append({"itemIdentifier": message_id})
    return {"batchItemFailures": failures}
