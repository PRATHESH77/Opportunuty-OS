"""Olostep API client.

Endpoints follow the official docs at https://docs.olostep.com:
POST /v1/searches   {query, limit, ...}
POST /v1/scrapes    {url_to_scrape, formats, ...}
POST /v1/maps       {url, ...}
POST /v1/answers    {task, json_format}
Auth: Authorization: Bearer <OLOSTEP_API_KEY>
"""
from app.core.config import settings
from app.integrations.http import post_json_with_retries

BASE_URL = "https://api.olostep.com/v1"


class OlostepError(Exception):
    pass


class OlostepClient:
    def __init__(self, api_key: str, timeout: float | None = None):
        if not api_key:
            raise OlostepError("Olostep API key is not configured.")
        self.api_key = api_key
        self.timeout = timeout or settings.HTTP_TIMEOUT_SECONDS

    def _post(self, path: str, payload: dict) -> dict:
        def _handle_error(response):
            raise OlostepError(f"Olostep returned HTTP {response.status_code} for {path}.")

        return post_json_with_retries(
            f"{BASE_URL}{path}",
            payload=payload,
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            timeout=self.timeout,
            error_cls=OlostepError,
            provider_label="Olostep",
            auth_error_message="Olostep rejected the API key (HTTP 401/403).",
            on_error_response=_handle_error,
        )

    def search_raw(
        self,
        query: str,
        limit: int = 10,
        include_domains: list[str] | None = None,
        exclude_domains: list[str] | None = None,
        scrape_options: dict | None = None,
    ) -> dict:
        payload: dict = {"query": query, "limit": max(1, min(limit, 25))}
        if include_domains:
            payload["include_domains"] = include_domains
        if exclude_domains:
            payload["exclude_domains"] = exclude_domains
        if scrape_options:
            payload["scrape_options"] = scrape_options
        return self._post("/searches", payload)

    def search(
        self,
        query: str,
        limit: int = 10,
        include_domains: list[str] | None = None,
        exclude_domains: list[str] | None = None,
        scrape_options: dict | None = None,
    ) -> list[dict]:
        data = self.search_raw(
            query,
            limit=limit,
            include_domains=include_domains,
            exclude_domains=exclude_domains,
            scrape_options=scrape_options,
        )
        result = data.get("result") or data
        links = result.get("links") or result.get("results") or []
        return links[:limit]

    def scrape(
        self,
        url: str,
        formats: list[str] | None = None,
        llm_extract: dict | None = None,
        country: str = "",
    ) -> dict:
        payload: dict = {"url_to_scrape": url, "formats": formats or ["markdown", "text"]}
        if llm_extract:
            payload["llm_extract"] = llm_extract
        if country:
            payload["country"] = country
        return self._post("/scrapes", payload)

    def map_site(self, url: str, search_query: str = "", top_n: int = 25) -> dict:
        payload: dict = {"url": url, "top_n": top_n}
        if search_query:
            payload["search_query"] = search_query
        return self._post("/maps", payload)

    def answer(self, task: str, json_format: dict | None = None) -> dict:
        payload: dict = {"task": task}
        if json_format:
            payload["json_format"] = json_format
        return self._post("/answers", payload)
