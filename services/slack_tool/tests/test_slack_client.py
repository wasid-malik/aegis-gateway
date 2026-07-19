import httpx
import pytest
import respx

from slack_tool.exceptions import NotFoundError, RateLimitedError, UpstreamError, UpstreamTimeoutError
from slack_tool.slack_client import SLACK_BASE_URL


@respx.mock
async def test_post_message_success(slack_client):
    respx.post(f"{SLACK_BASE_URL}/chat.postMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "channel": "C123", "ts": "1234.5678", "message": {}})
    )

    result = await slack_client.post_message("C123", "hello")

    assert result["ok"] is True
    assert result["ts"] == "1234.5678"


@respx.mock
async def test_post_message_ok_false_channel_not_found_raises_not_found(slack_client):
    # Slack signals this failure with HTTP 200 and ok:false in the body, not
    # an HTTP error status — the client must check the body, not just the code.
    respx.post(f"{SLACK_BASE_URL}/chat.postMessage").mock(
        return_value=httpx.Response(200, json={"ok": False, "error": "channel_not_found"})
    )

    with pytest.raises(NotFoundError):
        await slack_client.post_message("C_DOES_NOT_EXIST", "hello")


@respx.mock
async def test_post_message_ok_false_other_error_raises_upstream_error(slack_client):
    respx.post(f"{SLACK_BASE_URL}/chat.postMessage").mock(
        return_value=httpx.Response(200, json={"ok": False, "error": "not_in_channel"})
    )

    with pytest.raises(UpstreamError):
        await slack_client.post_message("C123", "hello")


@respx.mock
async def test_post_message_rate_limited_reads_real_retry_after_header(slack_client):
    respx.post(f"{SLACK_BASE_URL}/chat.postMessage").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "17"})
    )

    with pytest.raises(RateLimitedError) as exc_info:
        await slack_client.post_message("C123", "hello")

    assert exc_info.value.retry_after_seconds == 17


@respx.mock
async def test_post_message_rate_limited_falls_back_when_header_missing(slack_client):
    respx.post(f"{SLACK_BASE_URL}/chat.postMessage").mock(return_value=httpx.Response(429))

    with pytest.raises(RateLimitedError) as exc_info:
        await slack_client.post_message("C123", "hello")

    assert exc_info.value.retry_after_seconds == 5


@respx.mock
async def test_post_message_timeout(slack_client):
    respx.post(f"{SLACK_BASE_URL}/chat.postMessage").mock(side_effect=httpx.TimeoutException("too slow"))

    with pytest.raises(UpstreamTimeoutError):
        await slack_client.post_message("C123", "hello")
