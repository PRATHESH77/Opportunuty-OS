from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_workspace
from app.core.permissions import require_min_role
from app.database.database import get_db
from app.integrations.crustdata.client import CrustdataClient, CrustdataError
from app.integrations.llm.client import LlmError, chat
from app.integrations.olostep.client import OlostepClient, OlostepError
from app.schemas.integration import IntegrationConfigIn
from app.services.integration_service import (
    PROVIDERS,
    disconnect,
    get_credentials,
    integration_out,
    mark_test_result,
    save_credentials,
)

router = APIRouter(prefix="/integrations", tags=["integrations"])


@router.get("")
def list_integrations(workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, role = workspace
    return {
        "items": [integration_out(db, business.id, provider) for provider in PROVIDERS],
        "role": role,
    }


def _test_provider(db, business, provider: str) -> tuple[bool, str, str, str]:
    creds = get_credentials(db, business.id, provider)
    if provider == "olostep":
        try:
            raw = OlostepClient(creds.get("api_key", "")).search_raw("Indian MSME supplier tender", limit=1)
            links = (raw.get("result") or raw).get("links") or []
            exec_id = str(raw.get("id") or "")
            msg = f"Olostep responded with {len(links)} result(s)."
            return True, msg, msg, exec_id
        except OlostepError as exc:
            return False, str(exc), "", ""
    if provider == "crustdata":
        try:
            domain = (business.website or "example.com").replace("https://", "").replace("http://", "").split("/")[0]
            client = CrustdataClient(creds.get("api_key", ""))
            res = client.identify([domain])
            msg = f"Crustdata accepted the request for {domain} ({len(res)} match(es))."
            return True, msg, msg, ""
        except CrustdataError as exc:
            return False, str(exc), "", ""
    if provider == "openai":
        if not (creds.get("api_key") and creds.get("model")):
            return False, "OpenAI API key and model are required.", "", ""
        try:
            reply = chat(
                "Respond with OK.",
                "Connection test",
                max_tokens=5,
                provider="openai",
                api_key=creds.get("api_key", ""),
                model=creds.get("model", ""),
                base_url=creds.get("base_url", ""),
            )
            msg = f"OpenAI ({creds.get('model')}) responded: {reply[:40]}"
            return True, msg, msg, ""
        except LlmError as exc:
            return False, str(exc), "", ""
    if provider == "gemini":
        if not (creds.get("api_key") and creds.get("model")):
            return False, "Gemini API key and model are required.", "", ""
        try:
            reply = chat(
                "Respond with OK.",
                "Connection test",
                max_tokens=10,
                provider="gemini",
                api_key=creds.get("api_key", ""),
                model=creds.get("model", ""),
                base_url=creds.get("base_url", ""),
            )
            msg = f"Gemini ({creds.get('model')}) responded: {reply[:40]}"
            return True, msg, msg, ""
        except LlmError as exc:
            return False, str(exc), "", ""
    return False, "Unsupported provider.", "", ""


@router.post("/{provider}/configure")
def configure(provider: str, payload: IntegrationConfigIn, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, role = workspace
    require_min_role(role, "administrator")
    if provider not in PROVIDERS:
        raise HTTPException(status_code=404, detail="Unknown integration.")
    save_credentials(db, business.id, provider, payload.credentials, payload.config)
    return integration_out(db, business.id, provider)


@router.post("/{provider}/test")
def test(provider: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, role = workspace
    require_min_role(role, "administrator")
    if provider not in PROVIDERS:
        raise HTTPException(status_code=404, detail="Unknown integration.")
    ok, message, response_summary, execution_id = _test_provider(db, business, provider)
    mark_test_result(db, business.id, provider, ok, "" if ok else message, response_summary=response_summary, execution_id=execution_id)
    return {"ok": ok, "message": message, "execution_id": execution_id, "integration": integration_out(db, business.id, provider)}


@router.delete("/{provider}")
def remove(provider: str, workspace=Depends(get_workspace), db: Session = Depends(get_db)):
    business, role = workspace
    require_min_role(role, "administrator")
    if provider not in PROVIDERS:
        raise HTTPException(status_code=404, detail="Unknown integration.")
    disconnect(db, business.id, provider)
    return integration_out(db, business.id, provider)
