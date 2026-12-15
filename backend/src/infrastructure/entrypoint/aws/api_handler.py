"""Warm, API Gateway HTTP API v2 entrypoint for the FastAPI application."""

import json
import os

import boto3
from mangum import Mangum

from src.infrastructure.agents import telemetry
from src.infrastructure.billing import plans
from src.infrastructure.entrypoint.api.fastapi_app import create_app
from src.infrastructure.observability import error_tracking
from src.infrastructure.security.container import build_services
from src.infrastructure.security.middleware import validate_endpoint_policies
from src.infrastructure.security.settings import Settings


def _load_app_secrets():
    """Load app configuration from one JSON Secrets Manager value at cold start."""
    secret_arn = os.environ.get("SPAT_APP_SECRETS_ARN")
    if not secret_arn:
        raise RuntimeError(
            "SPAT_APP_SECRETS_ARN must identify the API application's Secrets Manager secret"
        )

    response = boto3.client("secretsmanager", region_name=os.getenv("AWS_REGION")).get_secret_value(
        SecretId=secret_arn
    )
    secret_string = response.get("SecretString")
    if not secret_string:
        raise RuntimeError("The API application secret must contain a JSON SecretString")
    try:
        values = json.loads(secret_string)
    except json.JSONDecodeError as exc:
        raise RuntimeError("The API application secret must contain a JSON object") from exc
    if not isinstance(values, dict) or any(not isinstance(key, str) for key in values):
        raise RuntimeError("The API application secret must contain a JSON object")

    for key, value in values.items():
        if key in {"AWS_REGION", "AWS_DEFAULT_REGION", "SPAT_RUNTIME", "SPAT_APP_SECRETS_ARN"}:
            raise RuntimeError("The API application secret cannot override Lambda runtime settings")
        if not isinstance(value, str):
            raise RuntimeError("All API application secret values must be strings")
        os.environ.setdefault(key, value)


_load_app_secrets()
_settings = Settings.from_env()
_services = build_services(_settings)
app = create_app(settings=_settings, services=_services)
# Mangum's lifespan cycle starts and stops for each invocation. Keep the service
# graph and database clients in module scope so warm Lambda environments reuse them.
app.state.services = _services
validate_endpoint_policies(app)
telemetry.setup("api")
error_tracking.setup("api")
plans.configured()

_asgi_handler = Mangum(app, lifespan="off")


def lambda_handler(event, context):
    if event.get("source") == "allectricity.lambda.prewarm":
        return {"statusCode": 200, "body": "warm"}
    try:
        return _asgi_handler(event, context)
    finally:
        telemetry.flush()
        error_tracking.flush_pending()
