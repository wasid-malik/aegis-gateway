import httpx

from search_tool.exceptions import RateLimitedError, UpstreamError, UpstreamTimeoutError

TAVILY_BASE_URL = "https://api.tavily.com"


class SearchClient:
    def __init__(self, api_key: str, timeout_seconds: float, base_url: str = TAVILY_BASE_URL):
        self._default_timeout_seconds = timeout_seconds
        self._client = httpx.AsyncClient(
            base_url=base_url,
            headers={"Authorization": f"Bearer {api_key}"},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def search(self, query: str, max_results: int, timeout_seconds: float | None = None) -> list[dict]:
        try:
            response = await self._client.post(
                "/search",
                json={"query": query, "max_results": max_results},
                timeout=timeout_seconds or self._default_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise UpstreamTimeoutError(f"Tavily search timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise UpstreamError(f"Tavily search failed: {exc}") from exc

        if response.status_code == 429:
            raise RateLimitedError("Tavily rate limit exceeded (429)")
        if response.status_code >= 400:
            raise UpstreamError(f"Tavily search returned {response.status_code}: {response.text}")

        return response.json().get("results", [])
