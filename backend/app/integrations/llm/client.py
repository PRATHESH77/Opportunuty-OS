"""LLM provider abstraction supporting OpenAI and Google Gemini native APIs."""
from abc import ABC, abstractmethod
import httpx

from app.core.config import settings


class LlmError(Exception):
    pass


class LLMProvider(ABC):
    name: str

    @abstractmethod
    def generate(self, system: str, user: str, max_tokens: int = 600, temperature: float = 0.2) -> str:
        raise NotImplementedError


class OpenAIProvider(LLMProvider):
    name = "openai"

    def __init__(self, api_key: str, model: str, base_url: str = ""):
        self.api_key = (api_key or "").strip()
        self.model = (model or "").strip()
        self.base_url = (base_url or "https://api.openai.com/v1").strip().rstrip("/")
        if not (self.api_key and self.model):
            raise LlmError("OpenAI API key and model are required.")

    def generate(self, system: str, user: str, max_tokens: int = 600, temperature: float = 0.2) -> str:
        url = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        last_error = None
        for _ in range(settings.MAX_AGENT_RETRIES + 1):
            try:
                with httpx.Client(timeout=60.0) as client:
                    response = client.post(url, json=payload, headers=headers)
                if response.status_code == 429:
                    last_error = "OpenAI rate limit reached (HTTP 429)."
                    continue
                if response.status_code in (401, 403):
                    raise LlmError("OpenAI rejected the API key or model access (HTTP 401/403).")
                if response.status_code == 404:
                    raise LlmError(f"OpenAI model '{self.model}' was not found (HTTP 404).")
                if response.status_code >= 400:
                    raise LlmError(f"OpenAI returned HTTP {response.status_code}.")
                data = response.json()
                return data["choices"][0]["message"]["content"].strip()
            except (KeyError, IndexError, TypeError) as exc:
                raise LlmError("OpenAI response did not include a message.") from exc
            except httpx.TimeoutException:
                last_error = "OpenAI request timed out."
            except httpx.HTTPError as exc:
                last_error = f"OpenAI request failed: {exc.__class__.__name__}."
        raise LlmError(last_error or "OpenAI request failed.")


class GeminiProvider(LLMProvider):
    """Native Google Gemini REST adapter (`generativelanguage.googleapis.com/v1beta`)."""

    name = "gemini"

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash", base_url: str = ""):
        self.api_key = (api_key or "").strip()
        self.model = (model or "gemini-2.5-flash").strip()
        if self.model.startswith("models/"):
            self.model = self.model.split("/", 1)[1]
        self.base_url = (base_url or settings.GEMINI_BASE_URL or "https://generativelanguage.googleapis.com/v1beta").strip().rstrip("/")
        if not self.api_key:
            raise LlmError("Gemini API key is required.")

    def generate(self, system: str, user: str, max_tokens: int = 600, temperature: float = 0.2) -> str:
        url = f"{self.base_url}/models/{self.model}:generateContent"
        payload: dict = {
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}

        headers = {
            "x-goog-api-key": self.api_key,
            "Content-Type": "application/json",
        }
        last_error = None
        for _ in range(settings.MAX_AGENT_RETRIES + 1):
            try:
                with httpx.Client(timeout=60.0) as client:
                    response = client.post(url, json=payload, headers=headers)
                if response.status_code == 429:
                    last_error = "Gemini quota or rate limit reached (HTTP 429)."
                    continue
                if response.status_code in (401, 403):
                    raise LlmError("Gemini rejected the API key (HTTP 401/403).")
                if response.status_code == 400:
                    detail = ""
                    try:
                        detail = response.json().get("error", {}).get("message", "")
                    except ValueError:
                        pass
                    if "api key" in detail.lower():
                        raise LlmError(f"Gemini invalid API key: {detail}")
                    raise LlmError(f"Gemini bad request (HTTP 400): {detail or 'invalid request'}")
                if response.status_code == 404:
                    raise LlmError(f"Gemini model '{self.model}' is unavailable (HTTP 404).")
                if response.status_code >= 400:
                    raise LlmError(f"Gemini returned HTTP {response.status_code}.")
                data = response.json()
                candidates = data.get("candidates") or []
                if not candidates:
                    raise LlmError("Gemini response returned no candidates.")
                parts = (candidates[0].get("content") or {}).get("parts") or []
                text_parts = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")]
                text = "\n".join(text_parts).strip()
                if not text:
                    raise LlmError("Gemini candidate contained no text output.")
                return text
            except httpx.TimeoutException:
                last_error = "Gemini request timed out."
            except httpx.HTTPError as exc:
                last_error = f"Gemini request failed: {exc.__class__.__name__}."
        raise LlmError(last_error or "Gemini request failed.")


def get_llm_provider(
    *,
    provider: str = "",
    api_key: str = "",
    model: str = "",
    base_url: str = "",
) -> LLMProvider:
    resolved = (provider or settings.LLM_PROVIDER or "").strip().lower()
    if resolved == "gemini" or (not resolved and settings.GEMINI_API_KEY and not settings.LLM_API_KEY):
        return GeminiProvider(
            api_key=api_key or settings.GEMINI_API_KEY,
            model=model or settings.GEMINI_MODEL or "gemini-2.5-flash",
            base_url=base_url or settings.GEMINI_BASE_URL,
        )
    if resolved in ("openai", "") and (api_key or settings.LLM_API_KEY):
        return OpenAIProvider(
            api_key=api_key or settings.LLM_API_KEY,
            model=model or settings.LLM_MODEL or "gpt-4o-mini",
            base_url=base_url or settings.LLM_BASE_URL,
        )
    raise LlmError("No LLM provider is configured.")


def chat(
    system: str,
    user: str,
    max_tokens: int = 600,
    *,
    api_key: str = "",
    model: str = "",
    base_url: str = "",
    provider: str = "",
    temperature: float = 0.2,
) -> str:
    adapter = get_llm_provider(provider=provider, api_key=api_key, model=model, base_url=base_url)
    return adapter.generate(system, user, max_tokens=max_tokens, temperature=temperature)
