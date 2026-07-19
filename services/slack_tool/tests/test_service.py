import httpx
import pytest
import respx
from sqlalchemy import select

import grpc

from slack_tool.models import ToolCallLog
from slack_tool.slack_client import SLACK_BASE_URL
from conftest import FakeAbort

from tools import slack_tool_pb2


async def _tool_call_logs(session_factory):
    async with session_factory() as session:
        result = await session.execute(select(ToolCallLog))
        return result.scalars().all()


@respx.mock
async def test_post_message_success_logs_call(servicer, context, session_factory):
    respx.post(f"{SLACK_BASE_URL}/chat.postMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "channel": "C123", "ts": "1111.2222", "message": {}})
    )
    request = slack_tool_pb2.PostMessageRequest(channel="C123", text="hello", idempotency_key="key-a")

    response = await servicer.PostMessage(request, context)

    assert response.channel == "C123"
    assert response.ts == "1111.2222"
    assert response.deduplicated is False

    logs = await _tool_call_logs(session_factory)
    assert len(logs) == 1
    assert logs[0].status == "success"


@respx.mock
async def test_post_message_retried_with_same_key_is_deduplicated_without_posting_again(
    servicer, context, session_factory
):
    route = respx.post(f"{SLACK_BASE_URL}/chat.postMessage").mock(
        return_value=httpx.Response(200, json={"ok": True, "channel": "C123", "ts": "1111.2222", "message": {}})
    )
    request = slack_tool_pb2.PostMessageRequest(channel="C123", text="hello", idempotency_key="key-b")

    first = await servicer.PostMessage(request, context)
    second = await servicer.PostMessage(request, context)

    assert first.deduplicated is False
    assert second.deduplicated is True
    assert second.ts == first.ts
    assert route.call_count == 1  # Slack was only ever actually called once

    logs = await _tool_call_logs(session_factory)
    assert len(logs) == 2  # both attempts are still individually audited
    assert all(log.status == "success" for log in logs)


async def test_post_message_rejects_empty_text_without_calling_slack(servicer, context, session_factory):
    request = slack_tool_pb2.PostMessageRequest(channel="C123", text="   ", idempotency_key="key-c")

    with pytest.raises(FakeAbort) as exc_info:
        await servicer.PostMessage(request, context)

    assert exc_info.value.code == grpc.StatusCode.INVALID_ARGUMENT

    logs = await _tool_call_logs(session_factory)
    assert logs[0].status == "error"
    assert logs[0].error_code == "INVALID_ARGUMENT"


async def test_post_message_concurrent_duplicate_returns_aborted(servicer, context, idempotency_store):
    # Simulate a genuinely concurrent request already holding the claim —
    # claim it directly, without ever completing it, exactly as a live
    # in-flight request would look.
    await idempotency_store.claim("key-d")
    request = slack_tool_pb2.PostMessageRequest(channel="C123", text="hello", idempotency_key="key-d")

    with pytest.raises(FakeAbort) as exc_info:
        await servicer.PostMessage(request, context)

    assert exc_info.value.code == grpc.StatusCode.ABORTED


@respx.mock
async def test_post_message_failure_releases_claim_so_retry_succeeds(servicer, context, session_factory):
    route = respx.post(f"{SLACK_BASE_URL}/chat.postMessage").mock(
        side_effect=[
            httpx.Response(200, json={"ok": False, "error": "not_in_channel"}),
            httpx.Response(200, json={"ok": True, "channel": "C123", "ts": "3333.4444", "message": {}}),
        ]
    )
    request = slack_tool_pb2.PostMessageRequest(channel="C123", text="hello", idempotency_key="key-e")

    with pytest.raises(FakeAbort) as exc_info:
        await servicer.PostMessage(request, context)
    assert exc_info.value.code == grpc.StatusCode.UNAVAILABLE

    # Retrying with the SAME key must be treated as a fresh attempt, not
    # blocked as "already in progress" — the failed attempt released its claim.
    response = await servicer.PostMessage(request, context)
    assert response.deduplicated is False
    assert response.ts == "3333.4444"
    assert route.call_count == 2

    logs = await _tool_call_logs(session_factory)
    assert [log.status for log in logs] == ["error", "success"]
