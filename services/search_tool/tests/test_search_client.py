import httpx
import pytest
import respx

from search_tool.exceptions import RateLimitedError, UpstreamError, UpstreamTimeoutError
from search_tool.search_client import TAVILY_BASE_URL


@respx.mock
async def test_search_success(search_client):
    respx.post(f"{TAVILY_BASE_URL}/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Claude Code",
                        "url": "https://claude.com/claude-code",
                        "content": "Anthropic's official CLI",
                        "score": 0.95,
                    }
                ]
            },
        )
    )

    results = await search_client.search("claude code", 5)

    assert results[0]["title"] == "Claude Code"


@respx.mock
async def test_search_rate_limited(search_client):
    respx.post(f"{TAVILY_BASE_URL}/search").mock(return_value=httpx.Response(429))

    with pytest.raises(RateLimitedError):
        await search_client.search("claude code", 5)


@respx.mock
async def test_search_upstream_error(search_client):
    respx.post(f"{TAVILY_BASE_URL}/search").mock(return_value=httpx.Response(500, text="internal error"))

    with pytest.raises(UpstreamError):
        await search_client.search("claude code", 5)


@respx.mock
async def test_search_timeout(search_client):
    respx.post(f"{TAVILY_BASE_URL}/search").mock(side_effect=httpx.TimeoutException("too slow"))

    with pytest.raises(UpstreamTimeoutError):
        await search_client.search("claude code", 5)
