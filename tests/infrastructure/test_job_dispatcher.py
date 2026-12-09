import json
from datetime import datetime, timedelta, timezone

from src.infrastructure.entrypoint.aws import sqs_worker
from src.infrastructure.jobs.dispatcher import SQSJobDispatcher
from src.infrastructure.jobs.queue_mapping import queue_for


class FakeSQS:
    def __init__(self):
        self.sent = []

    def send_message(self, **kwargs):
        self.sent.append(kwargs)
        return {"MessageId": "message-1"}


def test_queue_mapping_supports_explicit_queue_and_default():
    assert queue_for("spat.agent_run_step") == "agent"
    assert queue_for("spat.run_async_job", "documents") == "documents"
    assert queue_for("spat.unknown") == "default"


def test_sqs_dispatcher_sends_versioned_envelope_and_expiry():
    client = FakeSQS()
    dispatcher = SQSJobDispatcher(client=client, queue_urls={"agent": "https://sqs/agent"})

    result = dispatcher.enqueue("spat.agent_run_step", "run-1", task_id="task-1", expires=180)

    assert result["MessageId"] == "message-1"
    request = client.sent[0]
    assert request["QueueUrl"] == "https://sqs/agent"
    envelope = json.loads(request["MessageBody"])
    assert envelope["version"] == 1
    assert envelope["task_name"] == "spat.agent_run_step"
    assert envelope["args"] == ["run-1"]
    assert envelope["task_id"] == "task-1"
    assert envelope["queue"] == "agent"
    assert datetime.fromisoformat(envelope["expires_at"]) > datetime.now(timezone.utc)


def test_sqs_dispatcher_requires_url_for_logical_queue():
    dispatcher = SQSJobDispatcher(client=FakeSQS(), queue_urls={})

    try:
        dispatcher.enqueue("spat.agent_run_step", "run-1")
    except RuntimeError as error:
        assert "agent" in str(error)
    else:
        raise AssertionError("missing queue configuration should fail")


def test_lambda_handler_runs_registered_task_and_discards_expired(monkeypatch):
    ran = []
    monkeypatch.setattr(sqs_worker, "_run_task", lambda name, args, kwargs: ran.append((name, args, kwargs)))
    fresh = {"version": 1, "task_name": "spat.agent_run_step", "args": ["r"], "kwargs": {},
             "task_id": "fresh", "expires_at": None}
    expired = {**fresh, "task_id": "old",
               "expires_at": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()}

    response = sqs_worker.lambda_handler({"Records": [
        {"messageId": "m1", "body": json.dumps(fresh)},
        {"messageId": "m2", "body": json.dumps(expired)},
    ]}, None)

    assert response == {"batchItemFailures": []}
    assert ran == [("spat.agent_run_step", ["r"], {})]


def test_lambda_handler_returns_partial_batch_failures(monkeypatch):
    def fail(name, args, kwargs):
        raise RuntimeError("failure")

    monkeypatch.setattr(sqs_worker, "_run_task", fail)
    body = {"version": 1, "task_name": "spat.agent_run_step", "args": [], "kwargs": {}, "task_id": "x"}

    response = sqs_worker.lambda_handler({"Records": [{"messageId": "m1", "body": json.dumps(body)}]}, None)

    assert response == {"batchItemFailures": [{"itemIdentifier": "m1"}]}
