import httpx

from slack_tool.exceptions import NotFoundError, RateLimitedError, UpstreamError, UpstreamTimeoutError

SLACK_BASE_URL = "https://slack.com/api"

# Slack's 429 response documents a real Retry-After header, so this default
# is only a fallback for the (undocumented) case it's ever missing/malformed.
_DEFAULT_RETRY_AFTER_SECONDS = 5


class SlackClient:
    def __init__(self, bot_token: str, timeout_seconds: float, base_url: str = SLACK_BASE_URL):
        self._default_timeout_seconds = timeout_seconds
        self._client = httpx.AsyncClient(
            base_url=base_url,
            headers={"Authorization": f"Bearer {bot_token}"},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def post_message(self, channel: str, text: str, timeout_seconds: float | None = None) -> dict:
        try:
            response = await self._client.post(
                "/chat.postMessage",
                json={"channel": channel, "text": text},
                timeout=timeout_seconds or self._default_timeout_seconds,
            )
        except httpx.TimeoutException as exc:
            raise UpstreamTimeoutError(f"Slack chat.postMessage timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise UpstreamError(f"Slack chat.postMessage failed: {exc}") from exc

        if response.status_code == 429:
            retry_after = _parse_retry_after(response.headers.get("Retry-After"))
            raise RateLimitedError("Slack rate limit exceeded (429)", retry_after_seconds=retry_after)
        if response.status_code >= 400:
            raise UpstreamError(f"Slack chat.postMessage returned {response.status_code}: {response.text}")

        # Slack's Web API responds 200 for almost everything, including
        # API-level errors — success/failure is signaled by the "ok" field
        # in the JSON body, not the HTTP status code.
        payload = response.json()
        if not payload.get("ok"):
            error_code = payload.get("error", "unknown_error")
            if error_code == "channel_not_found":
                raise NotFoundError(f"Slack channel not found: {channel}")
            raise UpstreamError(f"Slack chat.postMessage returned ok=false: {error_code}")

        return payload


def _parse_retry_after(raw_value: str | None) -> int:
    if raw_value is None:
        return _DEFAULT_RETRY_AFTER_SECONDS
    try:
        return int(raw_value)
    except ValueError:
        return _DEFAULT_RETRY_AFTER_SECONDS
