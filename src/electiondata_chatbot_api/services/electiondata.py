import json
from typing import Any

import httpx

from electiondata_chatbot_api.config import Settings


class ElectionDataAPIError(RuntimeError):
    """Raised when the upstream ElectionData API cannot satisfy a tool call."""


class ElectionDataClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.base_url = settings.electiondata_api_base.rstrip("/")

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.settings.electiondata_api_key:
            headers["Authorization"] = f"Bearer {self.settings.electiondata_api_key}"
        return headers

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        if not self.settings.electiondata_api_key:
            raise ElectionDataAPIError("ELECTIONDATA_API_KEY is not configured")
        url = f"{self.base_url}/{path.lstrip('/')}"
        async with httpx.AsyncClient(timeout=self.settings.http_timeout_seconds) as client:
            response = await client.get(url, params=params, headers=self._headers())
        if response.status_code >= 400:
            detail = response.text[:500]
            raise ElectionDataAPIError(
                f"ElectionData API returned {response.status_code} for {path}: {detail}"
            )
        return response.json()


def limit_items(data: Any, limit: int) -> Any:
    if isinstance(data, list):
        return data[:limit]
    if isinstance(data, dict):
        limited: dict[str, Any] = {}
        for key, value in data.items():
            limited[key] = limit_items(value, limit) if isinstance(value, list) else value
        return limited
    return data


def fuzzy_filter(items: list[dict[str, Any]], query: str, fields: tuple[str, ...]) -> list[dict[str, Any]]:
    if not query:
        return items
    tokens = query.lower().split()
    if not tokens:
        return items
    matches = []
    for item in items:
        haystack = " ".join(str(item.get(field, "")) for field in fields).lower()
        if all(token in haystack for token in tokens):
            matches.append(item)
    return matches


def as_json(data: Any, limit: int) -> str:
    return json.dumps(limit_items(data, limit), ensure_ascii=False, default=str)
