"""LLM clients for OpenRouter and Amazon Bedrock's OpenAI-compatible API.

Variables:
- LLM_PROVIDER         `openrouter` (default) or `bedrock`.
- OpenRouter: OPENROUTER_API_KEY, OPENROUTER_MODEL, optional OPENROUTER_BASE_URL.
- Bedrock: BEDROCK_API_KEY, BEDROCK_DEFAULT_MODEL_ID, AWS_REGION and optional BEDROCK_MODEL_MAP JSON.
  The map translates existing Phoenix/OpenRouter model names to Bedrock model IDs supported by both
  Chat Completions and Responses. `bedrock-mantle` model cards can require the `/openai/v1` path.
Each application still selects only an approved logical model in its Phoenix prompt (llm_models.py).
"""

import json
import os

from src.infrastructure.agents.llm_models import APPROVED_MODELS

OPENROUTER_URL = "https://openrouter.ai/api/v1"
# OpenRouter names models `<provider>/<model>`; a bare name (from an older Phoenix prompt version or
# an override written as `gpt-4.1`) is an OpenAI model.
BARE_MODEL_PROVIDER = "openai"


def api_key() -> str:
    if provider() == "bedrock":
        return os.getenv("BEDROCK_API_KEY", "").strip()
    return os.getenv("OPENROUTER_API_KEY", "").strip()


def base_url() -> str:
    if provider() == "bedrock":
        configured = os.getenv("BEDROCK_OPENAI_BASE_URL", "").strip()
        if configured:
            return configured
        region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-1"
        return f"https://bedrock-mantle.{region}.api.aws/openai/v1"
    return os.getenv("OPENROUTER_BASE_URL", "").strip() or OPENROUTER_URL


def provider() -> str:
    selected = os.getenv("LLM_PROVIDER", "openrouter").strip().lower()
    if selected not in {"openrouter", "bedrock"}:
        raise ValueError("LLM_PROVIDER must be 'openrouter' or 'bedrock'")
    return selected


def default_model() -> str:
    if provider() == "bedrock":
        return os.getenv("BEDROCK_DEFAULT_MODEL_ID", "").strip()
    return os.getenv("OPENROUTER_MODEL", "").strip()


def configured() -> bool:
    return bool(api_key() and default_model())


def _bedrock_model_map() -> dict[str, str]:
    raw = os.getenv("BEDROCK_MODEL_MAP", "").strip()
    if not raw:
        return {}
    try:
        mapping = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("BEDROCK_MODEL_MAP must be a JSON object") from exc
    if not isinstance(mapping, dict) or any(
        not isinstance(key, str) or not isinstance(value, str) or not value.strip()
        for key, value in mapping.items()
    ):
        raise ValueError("BEDROCK_MODEL_MAP must map model names to non-empty model IDs")
    return mapping


def qualify(model: str) -> str:
    model = model.strip()
    logical_model = model if "/" in model else f"{BARE_MODEL_PROVIDER}/{model}"
    if provider() == "bedrock":
        return _bedrock_model_map().get(logical_model, default_model())
    return logical_model


def approved_models() -> dict:
    """The approved OpenRouter models (llm_models.py): id -> {index, price, use}."""
    return APPROVED_MODELS


def is_approved(model_id: str) -> bool:
    return qualify(model_id) in approved_models()


def model(*preferred: str | None) -> str:
    """First approved choice (prompt version/override), translated for its provider."""
    for choice in (*preferred, default_model()):
        if choice and choice.strip():
            if provider() == "bedrock" and choice == default_model():
                return choice
            logical_model = choice if "/" in choice else f"{BARE_MODEL_PROVIDER}/{choice}"
            if provider() == "bedrock":
                return _bedrock_model_map().get(logical_model, default_model())
            return logical_model
    if provider() == "bedrock":
        raise RuntimeError("Define BEDROCK_DEFAULT_MODEL_ID")
    raise RuntimeError("Define OPENROUTER_MODEL (por ejemplo openai/gpt-4.1)")


def client():
    from openai import OpenAI

    if not api_key():
        raise RuntimeError("Define BEDROCK_API_KEY" if provider() == "bedrock" else "Define OPENROUTER_API_KEY")
    return OpenAI(api_key=api_key(), base_url=base_url())
