import httpx
import pytest
import respx

from github_tool.exceptions import NotFoundError, UpstreamError, UpstreamTimeoutError
from github_tool.github_client import GITHUB_API_BASE_URL


@respx.mock
async def test_search_repositories_success(github_client):
    respx.get(f"{GITHUB_API_BASE_URL}/search/repositories").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "full_name": "anthropics/claude-code",
                        "description": "CLI for Claude Code",
                        "stargazers_count": 100,
                        "html_url": "https://github.com/anthropics/claude-code",
                    }
                ]
            },
        )
    )

    results = await github_client.search_repositories("claude code", 10)

    assert results[0]["full_name"] == "anthropics/claude-code"


@respx.mock
async def test_search_repositories_upstream_error(github_client):
    respx.get(f"{GITHUB_API_BASE_URL}/search/repositories").mock(
        return_value=httpx.Response(500, text="internal error")
    )

    with pytest.raises(UpstreamError):
        await github_client.search_repositories("claude code", 10)


@respx.mock
async def test_get_issue_success(github_client):
    respx.get(f"{GITHUB_API_BASE_URL}/repos/anthropics/claude-code/issues/1").mock(
        return_value=httpx.Response(
            200,
            json={
                "number": 1,
                "title": "Example issue",
                "state": "open",
                "body": "Something broke",
                "html_url": "https://github.com/anthropics/claude-code/issues/1",
            },
        )
    )

    issue = await github_client.get_issue("anthropics", "claude-code", 1)

    assert issue["number"] == 1
    assert issue["state"] == "open"


@respx.mock
async def test_get_issue_not_found(github_client):
    respx.get(f"{GITHUB_API_BASE_URL}/repos/anthropics/does-not-exist/issues/1").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )

    with pytest.raises(NotFoundError):
        await github_client.get_issue("anthropics", "does-not-exist", 1)


@respx.mock
async def test_get_issue_timeout(github_client):
    respx.get(f"{GITHUB_API_BASE_URL}/repos/anthropics/claude-code/issues/1").mock(
        side_effect=httpx.TimeoutException("upstream took too long")
    )

    with pytest.raises(UpstreamTimeoutError):
        await github_client.get_issue("anthropics", "claude-code", 1)
