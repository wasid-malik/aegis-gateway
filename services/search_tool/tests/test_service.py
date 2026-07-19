import httpx
import pytest
import respx
from google.rpc import error_details_pb2, status_pb2
from sqlalchemy import select

import grpc

from search_tool.models import ToolCallLog
from search_tool.search_client import TAVILY_BASE_URL
from conftest import FakeAbort

from tools import search_tool_pb2


async def _tool_call_logs(session_factory):
    async with session_factory() as session:
        result = await session.execute(select(ToolCallLog))
        return result.scalars().all()


def _decode_status(fake_abort: FakeAbort) -> status_pb2.Status:
    (_, serialized_status), = fake_abort.trailing_metadata
    return status_pb2.Status.FromString(serialized_status)


@respx.mock
async def test_search_web_success_logs_call(servicer, context, session_factory):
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
    request = search_tool_pb2.SearchWebRequest(query="claude code", max_results=5)

    response = await servicer.SearchWeb(request, context)

    assert len(response.results) == 1
    assert response.results[0].title == "Claude Code"

    logs = await _tool_call_logs(session_factory)
    assert len(logs) == 1
    assert logs[0].status == "success"


async def test_search_web_rejects_empty_query_without_calling_upstream(servicer, context, session_factory):
    request = search_tool_pb2.SearchWebRequest(query="   ", max_results=5)

    with pytest.raises(FakeAbort) as exc_info:
        await servicer.SearchWeb(request, context)

    assert exc_info.value.code == grpc.StatusCode.INVALID_ARGUMENT

    logs = await _tool_call_logs(session_factory)
    assert logs[0].status == "error"
    assert logs[0].error_code == "INVALID_ARGUMENT"


async def test_search_web_rejects_max_results_above_tavily_ceiling(servicer, context):
    request = search_tool_pb2.SearchWebRequest(query="claude code", max_results=25)

    with pytest.raises(FakeAbort) as exc_info:
        await servicer.SearchWeb(request, context)

    assert exc_info.value.code == grpc.StatusCode.INVALID_ARGUMENT


@respx.mock
async def test_search_web_rate_limited_maps_to_resource_exhausted_with_retry_info(servicer, context, session_factory):
    respx.post(f"{TAVILY_BASE_URL}/search").mock(return_value=httpx.Response(429))
    request = search_tool_pb2.SearchWebRequest(query="claude code", max_results=5)

    with pytest.raises(FakeAbort) as exc_info:
        await servicer.SearchWeb(request, context)

    assert exc_info.value.code == grpc.StatusCode.RESOURCE_EXHAUSTED

    status = _decode_status(exc_info.value)
    assert len(status.details) == 2

    error_info = error_details_pb2.ErrorInfo()
    status.details[0].Unpack(error_info)
    assert error_info.reason == "RATE_LIMITED"

    retry_info = error_details_pb2.RetryInfo()
    status.details[1].Unpack(retry_info)
    assert retry_info.retry_delay.seconds == 5

    logs = await _tool_call_logs(session_factory)
    assert logs[0].status == "error"
    assert logs[0].error_code == "RATE_LIMITED"


@respx.mock
async def test_search_web_upstream_timeout(servicer, context):
    respx.post(f"{TAVILY_BASE_URL}/search").mock(side_effect=httpx.TimeoutException("too slow"))
    request = search_tool_pb2.SearchWebRequest(query="claude code", max_results=5)

    with pytest.raises(FakeAbort) as exc_info:
        await servicer.SearchWeb(request, context)

    assert exc_info.value.code == grpc.StatusCode.DEADLINE_EXCEEDED
