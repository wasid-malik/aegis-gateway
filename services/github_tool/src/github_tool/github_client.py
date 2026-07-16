import httpx

from github_tool.exceptions import NotFoundError, UpstreamError, UpstreamTimeoutError

GITHUB_API_BASE_URL = "https://api.github.com"


class GithubClient:
    def __init__(self, token: str, timeout_seconds: float, base_url: str = GITHUB_API_BASE_URL):
        self._default_timeout_seconds = timeout_seconds
        self._client = httpx.AsyncClient(
            base_url=base_url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def search_repositories(
        self, query: str, max_results: int, timeout_seconds: float | None = None
    ) -> list[dict]:
        response = await self._get(
            "/search/repositories",
            params={"q": query, "per_page": max_results},
            timeout_seconds=timeout_seconds,
            operation="search_repositories",
        )
        if response.status_code >= 400:
            raise UpstreamError(f"GitHub search returned {response.status_code}: {response.text}")
        return response.json().get("items", [])

    async def get_issue(
        self, owner: str, repo: str, issue_number: int, timeout_seconds: float | None = None
    ) -> dict:
        response = await self._get(
            f"/repos/{owner}/{repo}/issues/{issue_number}",
            params=None,
            timeout_seconds=timeout_seconds,
            operation="get_issue",
        )
        if response.status_code == 404:
            raise NotFoundError(f"Issue {owner}/{repo}#{issue_number} not found")
        if response.status_code >= 400:
            raise UpstreamError(f"GitHub get_issue returned {response.status_code}: {response.text}")
        return response.json()

    async def _get(
        self,
        path: str,
        *,
        params: dict | None,
        timeout_seconds: float | None,
        operation: str,
    ) -> httpx.Response:
        try:
            return await self._client.get(
                path,
                params=params,
                timeout=timeout_seconds or self._default_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise UpstreamTimeoutError(f"GitHub {operation} timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise UpstreamError(f"GitHub {operation} failed: {exc}") from exc
