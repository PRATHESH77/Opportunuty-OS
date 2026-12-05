"""Crustdata API client.

Endpoints follow https://docs.crustdata.com (API version 2025-11-01):
POST /company/search       structured filters or ranked search {search: {query, mode}}
POST /company/identify     resolve a domain/name to a company
POST /company/enrich       full company profile for domains or names
POST /person/search        people search
Auth: Authorization: Bearer <CRUSTDATA_API_KEY>; header x-api-version.
"""
import httpx

from app.core.config import settings

BASE_URL = "https://api.crustdata.com"
API_VERSION = "2025-11-01"


class CrustdataError(Exception):
    pass


class CrustdataClient:
    def __init__(self, api_key: str, timeout: float | None = None):
        if not api_key:
            raise CrustdataError("Crustdata API key is not configured.")
        self.api_key = api_key
        self.timeout = timeout or settings.HTTP_TIMEOUT_SECONDS

    def _headers(self) -> dict:
        return {
            "authorization": f"Bearer {self.api_key}",
            "content-type": "application/json",
            "x-api-version": API_VERSION,
        }

    def _post(self, path: str, payload: dict):
        last_error = None
        for _ in range(settings.MAX_AGENT_RETRIES + 1):
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    response = client.post(f"{BASE_URL}{path}", json=payload, headers=self._headers())
                if response.status_code == 429:
                    last_error = "Crustdata rate limit reached (HTTP 429)."
                    continue
                if response.status_code in (401, 403):
                    raise CrustdataError("Crustdata rejected the API key or your plan does not include this endpoint.")
                if response.status_code >= 400:
                    raise CrustdataError(f"Crustdata returned HTTP {response.status_code} for {path}.")
                return response.json()
            except httpx.TimeoutException:
                last_error = "Crustdata request timed out."
            except httpx.HTTPError as exc:
                last_error = f"Crustdata network error: {exc.__class__.__name__}."
        raise CrustdataError(last_error or "Crustdata request failed.")

    @staticmethod
    def _extract_list(data) -> list[dict]:
        if isinstance(data, list):
            return data
        if not isinstance(data, dict):
            return []
        if isinstance(data.get("companies"), list):
            return data["companies"]
        if isinstance(data.get("results"), list):
            return data["results"]
        if data.get("company") or data.get("basic_info"):
            return [data]
        return []

    def search_companies(
        self,
        query: str = "",
        limit: int = 10,
        filters: dict | None = None,
        fields: list[str] | None = None,
        mode: str = "hybrid",
    ) -> list[dict]:
        payload: dict = {"limit": max(1, min(limit, 100))}
        if filters:
            payload["filters"] = filters
        elif query:
            payload["search"] = {"query": query, "mode": mode}
        else:
            raise CrustdataError("Provide either search query or structured filters for Crustdata company search.")
        if fields:
            payload["fields"] = fields
        try:
            data = self._post("/company/search", payload)
        except CrustdataError:
            # If requested fields exceed plan tier, retry with default basic fields.
            if "fields" in payload:
                payload.pop("fields", None)
                data = self._post("/company/search", payload)
            else:
                raise
        return self._extract_list(data)

    def enrich(
        self,
        domains: list[str] | None = None,
        names: list[str] | None = None,
        fields: list[str] | None = None,
        exact_match: bool = False,
    ) -> list[dict]:
        payload: dict = {}
        if domains:
            payload["domains"] = domains[:25]
        elif names:
            payload["names"] = names[:25]
        else:
            raise CrustdataError("Domains or names are required for Crustdata enrichment.")
        if exact_match:
            payload["exact_match"] = True
        if fields:
            payload["fields"] = fields
        else:
            payload["fields"] = ["basic_info", "headcount", "funding", "locations"]
        try:
            data = self._post("/company/enrich", payload)
        except CrustdataError:
            if payload.get("fields") and payload["fields"] != ["basic_info"]:
                payload["fields"] = ["basic_info"]
                data = self._post("/company/enrich", payload)
            else:
                raise
        return self._extract_list(data)

    def identify(self, domains: list[str] | None = None, names: list[str] | None = None) -> list[dict]:
        payload: dict = {}
        if domains:
            payload["domains"] = domains[:25]
        elif names:
            payload["names"] = names[:25]
        else:
            raise CrustdataError("Domains or names are required for Crustdata identify.")
        data = self._post("/company/identify", payload)
        return self._extract_list(data)

    def search_people(self, name: str, limit: int = 5) -> list[dict]:
        payload = {"filters": {"field": "basic_profile.name", "type": "=", "value": name}, "limit": limit}
        data = self._post("/person/search", payload)
        return data.get("profiles") or []
