"""Safe wrapper around OpenAI & Gemini providers with optional Pydantic JSON validation."""
import json
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.integrations.llm.client import LlmError, chat

T = TypeVar("T", bound=BaseModel)


def _resolve_workspace_llm(db, business_id: str) -> dict:
    if db is None or not business_id:
        return {}
    from app.services.integration_service import get_credentials, is_configured

    # Prefer verified/configured Gemini or OpenAI credentials for this workspace
    for provider in ("gemini", "openai"):
        if is_configured(db, business_id, provider):
            creds = get_credentials(db, business_id, provider)
            return {
                "provider": provider,
                "api_key": creds.get("api_key", ""),
                "model": creds.get("model", ""),
                "base_url": creds.get("base_url", ""),
            }
    return {}


def generate_text(
    system: str,
    user: str,
    max_tokens: int = 600,
    *,
    db=None,
    business_id: str = "",
    provider: str = "",
) -> str | None:
    creds = _resolve_workspace_llm(db, business_id)
    try:
        return chat(
            system,
            user,
            max_tokens=max_tokens,
            api_key=creds.get("api_key", ""),
            model=creds.get("model", ""),
            base_url=creds.get("base_url", ""),
            provider=provider or creds.get("provider", ""),
        )
    except LlmError:
        return None


def generate_structured_json(
    system: str,
    user: str,
    schema: type[T],
    max_tokens: int = 800,
    *,
    db=None,
    business_id: str = "",
    provider: str = "",
) -> T | None:
    raw = generate_text(system, user, max_tokens=max_tokens, db=db, business_id=business_id, provider=provider)
    if not raw:
        return None
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL).strip()
    try:
        parsed = json.loads(cleaned)
        return schema.model_validate(parsed)
    except (ValueError, ValidationError):
        return None
