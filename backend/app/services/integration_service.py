"""Credential resolution for integrations.

Credentials saved from the UI are encrypted at rest; environment variables act
as a fallback so a deployment can be configured without touching the database.
Secrets are never returned to the browser.
"""
import json
from datetime import datetime, timezone

from sqlalchemy import select

from app.core.config import settings
from app.core.security import decrypt_secret, encrypt_secret, mask_secret
from app.models import Integration

PROVIDERS = {
    "olostep": {
        "name": "Olostep",
        "description": "Web search, site mapping, crawling and structured extraction for opportunity discovery.",
        "category": "Discovery",
        "fields": [
            {"key": "api_key", "label": "API key", "secret": True, "env": "OLOSTEP_API_KEY", "placeholder": "olostep_..."},
        ],
        "docs": "https://docs.olostep.com",
    },
    "crustdata": {
        "name": "Crustdata",
        "description": "Company and people intelligence used to enrich buyers and target accounts.",
        "category": "Intelligence",
        "fields": [
            {"key": "api_key", "label": "API key", "secret": True, "env": "CRUSTDATA_API_KEY", "placeholder": "crustdata_..."},
        ],
        "docs": "https://docs.crustdata.com",
    },
    "openai": {
        "name": "OpenAI",
        "description": "OpenAI-compatible LLM for extraction assistance, summaries and proposal drafting.",
        "category": "AI",
        "fields": [
            {"key": "api_key", "label": "API key", "secret": True, "env": "LLM_API_KEY", "placeholder": "sk-..."},
            {"key": "model", "label": "Model", "secret": False, "env": "LLM_MODEL", "placeholder": "gpt-4o-mini"},
            {"key": "base_url", "label": "Base URL", "secret": False, "env": "LLM_BASE_URL", "placeholder": "https://api.openai.com/v1"},
        ],
        "docs": "https://platform.openai.com/docs/api-reference",
    },
    "gemini": {
        "name": "Gemini",
        "description": "Google Gemini native API for tender summarisation, research notes and proposal drafting.",
        "category": "AI",
        "fields": [
            {"key": "api_key", "label": "API key", "secret": True, "env": "GEMINI_API_KEY", "placeholder": "AIza..."},
            {"key": "model", "label": "Model", "secret": False, "env": "GEMINI_MODEL", "placeholder": "gemini-2.5-flash"},
            {"key": "base_url", "label": "Base URL", "secret": False, "env": "GEMINI_BASE_URL", "placeholder": "https://generativelanguage.googleapis.com/v1beta"},
        ],
        "docs": "https://ai.google.dev/gemini-api/docs",
    },
}


def _env_value(provider: str, key: str) -> str:
    definition = PROVIDERS.get(provider, {})
    for field in definition.get("fields", []):
        if field["key"] == key and field.get("env"):
            return str(getattr(settings, field["env"], "") or "")
    return ""


def get_integration(db, business_id: str, provider: str) -> Integration | None:
    return db.execute(
        select(Integration).where(Integration.business_id == business_id, Integration.provider == provider)
    ).scalars().first()


def get_credentials(db, business_id: str, provider: str) -> dict:
    if provider not in PROVIDERS:
        return {}
    record = get_integration(db, business_id, provider)
    stored = {}
    if record and record.credentials:
        try:
            stored = json.loads(decrypt_secret(record.credentials) or "{}")
        except ValueError:
            stored = {}
    values = {}
    for field in PROVIDERS[provider]["fields"]:
        key = field["key"]
        values[key] = stored.get(key) or _env_value(provider, key)
    if record and record.config:
        for k, v in (record.config or {}).items():
            if k not in ("last_response", "last_execution_id") and v:
                values[k] = v
    if provider == "gemini" and not values.get("model"):
        values["model"] = "gemini-2.5-flash"
    if provider == "openai" and not values.get("base_url"):
        values["base_url"] = "https://api.openai.com/v1"
    return values


def is_configured(db, business_id: str, provider: str) -> bool:
    if provider not in PROVIDERS:
        return False
    creds = get_credentials(db, business_id, provider)
    if provider in ("olostep", "crustdata"):
        return bool(creds.get("api_key"))
    if provider == "openai":
        return bool(creds.get("api_key") and creds.get("model"))
    if provider == "gemini":
        return bool(creds.get("api_key") and creds.get("model"))
    return False


def save_credentials(db, business_id: str, provider: str, credentials: dict, config: dict) -> Integration:
    record = get_integration(db, business_id, provider)
    if not record:
        record = Integration(business_id=business_id, provider=provider)
        db.add(record)
    cleaned = {k: (v or "").strip() for k, v in credentials.items() if v}
    existing = {}
    if record.credentials:
        try:
            existing = json.loads(decrypt_secret(record.credentials) or "{}")
        except ValueError:
            existing = {}
    existing.update(cleaned)
    record.credentials = encrypt_secret(json.dumps(existing)) if existing else ""
    record.config = {**(record.config or {}), **(config or {})}
    db.flush()
    # Never mark Connected until an authenticated connection test succeeds.
    record.status = "configured" if is_configured(db, business_id, provider) else "disconnected"
    record.last_error = ""
    db.commit()
    return record


def disconnect(db, business_id: str, provider: str) -> None:
    record = get_integration(db, business_id, provider)
    if record:
        record.status = "disconnected"
        record.credentials = ""
        record.config = {}
        record.last_error = ""
        record.last_success_at = ""
        record.last_tested_at = ""
        db.commit()


def is_connected(db, business_id: str, provider: str) -> bool:
    record = get_integration(db, business_id, provider)
    return bool(record and record.status == "connected" and is_configured(db, business_id, provider))


def integration_out(db, business_id: str, provider: str) -> dict:
    record = get_integration(db, business_id, provider)
    definition = PROVIDERS[provider]
    values = get_credentials(db, business_id, provider)

    field_rows = []
    for field in definition["fields"]:
        value = values.get(field["key"], "")
        field_rows.append({
            "key": field["key"],
            "label": field["label"],
            "secret": field["secret"],
            "placeholder": field.get("placeholder", ""),
            "env": field.get("env"),
            "value": "" if field["secret"] else value,
            "masked": mask_secret(value) if field["secret"] and value else "",
            "satisfied": bool(value),
        })

    env_configured = any(_env_value(provider, f["key"]) for f in definition["fields"])
    configured = is_configured(db, business_id, provider)
    verified_connected = bool(record and record.status == "connected" and configured)
    status = record.status if record else ("env_configured" if env_configured else "disconnected")
    config_data = dict(record.config or {}) if record else {}
    return {
        "provider": provider,
        "name": definition["name"],
        "description": definition["description"],
        "category": definition["category"],
        "docs_url": definition["docs"],
        "status": status,
        "configured": configured,
        "connected": verified_connected,
        "env_configured": env_configured,
        "fields": field_rows,
        "config": config_data,
        "last_success_at": record.last_success_at if record else "",
        "last_tested_at": record.last_tested_at if record else "",
        "last_error": record.last_error if record else "",
        "last_response": config_data.get("last_response", ""),
        "last_execution_id": config_data.get("last_execution_id", ""),
    }


def mark_test_result(
    db,
    business_id: str,
    provider: str,
    ok: bool,
    error: str = "",
    response_summary: str = "",
    execution_id: str = "",
) -> None:
    record = get_integration(db, business_id, provider)
    if not record:
        record = Integration(business_id=business_id, provider=provider)
        db.add(record)
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
    record.last_tested_at = now
    config_data = dict(record.config or {})
    if response_summary:
        config_data["last_response"] = response_summary[:500]
    if execution_id:
        config_data["last_execution_id"] = execution_id[:120]
    record.config = config_data
    if ok:
        record.status = "connected"
        record.last_success_at = now
        record.last_error = ""
    else:
        record.status = "error"
        record.last_error = error[:500]
    db.commit()
