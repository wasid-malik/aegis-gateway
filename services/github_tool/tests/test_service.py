import httpx
import pytest
import respx
from sqlalchemy import select

from github_tool.github_client import GITHUB_API_BASE_URL
from github_tool.models import ToolCallLog
from conftest import FakeAbort, FakeContext

import grpc

from tools import github_tool_pb2


async def _tool_call_logs(session_factory):
    async with session_factory() as session:
        result = await session.execute(select(ToolCallLog))
        return result.scalars().all()


@respx.mock
async def test_search_repositories_success_logs_call(servicer, context, session_factory):
    respx.get(f"{GITHUB_API_BASE_URL}/search/repositories").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "full_name": "anthropics/claude-code",
                        "description": "CLI",
                        "stargazers_count": 42,
                        "html_url": "https://github.com/anthropics/claude-code",
                    }
                ]
            },
        )
    )
    request = github_tool_pb2.SearchRepositoriesRequest(query="claude code", max_results=5)

    response = await servicer.SearchRepositories(request, context)

    assert len(response.repositories) == 1
    assert response.repositories[0].full_name == "anthropics/claude-code"

    logs = await _tool_call_logs(session_factory)
    assert len(logs) == 1
    assert logs[0].status == "success"
    assert logs[0].operation == "SearchRepositories"


async def test_search_repositories_rejects_empty_query_without_calling_github(servicer, context, session_factory):
    request = github_tool_pb2.SearchRepositoriesRequest(query="   ", max_results=5)

    with pytest.raises(FakeAbort) as exc_info:
        # No respx mock registered — if the client tried to hit the network,
        # this would raise a connection error instead of FakeAbort, so a
        # passing test also proves validation short-circuits before the call.
        await servicer.SearchRepositories(request, context)

    assert exc_info.value.code == grpc.StatusCode.INVALID_ARGUMENT

    logs = await _tool_call_logs(session_factory)
    assert len(logs) == 1
    assert logs[0].status == "error"
    assert logs[0].error_code == "INVALID_ARGUMENT"


@respx.mock
async def test_get_issue_not_found(servicer, context, session_factory):
    respx.get(f"{GITHUB_API_BASE_URL}/repos/anthropics/does-not-exist/issues/1").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )
    request = github_tool_pb2.GetIssueRequest(owner="anthropics", repo="does-not-exist", issue_number=1)

    with pytest.raises(FakeAbort) as exc_info:
        await servicer.GetIssue(request, context)

    assert exc_info.value.code == grpc.StatusCode.NOT_FOUND

    logs = await _tool_call_logs(session_factory)
    assert logs[0].status == "error"
    assert logs[0].error_code == "NOT_FOUND"


@respx.mock
async def test_get_issue_upstream_timeout(servicer, context, session_factory):
    respx.get(f"{GITHUB_API_BASE_URL}/repos/anthropics/claude-code/issues/1").mock(
        side_effect=httpx.TimeoutException("too slow")
    )
    request = github_tool_pb2.GetIssueRequest(owner="anthropics", repo="claude-code", issue_number=1)

    with pytest.raises(FakeAbort) as exc_info:
        await servicer.GetIssue(request, context)

    assert exc_info.value.code == grpc.StatusCode.DEADLINE_EXCEEDED


async def test_get_issue_rejects_invalid_owner(servicer, context):
    request = github_tool_pb2.GetIssueRequest(owner="not valid!", repo="repo", issue_number=1)

    with pytest.raises(FakeAbort) as exc_info:
        await servicer.GetIssue(request, context)

    assert exc_info.value.code == grpc.StatusCode.INVALID_ARGUMENT


async def test_get_issue_rejects_negative_issue_number(servicer, context):
    request = github_tool_pb2.GetIssueRequest(owner="anthropics", repo="claude-code", issue_number=-1)

    with pytest.raises(FakeAbort) as exc_info:
        await servicer.GetIssue(request, context)

    assert exc_info.value.code == grpc.StatusCode.INVALID_ARGUMENT


def test_effective_timeout_uses_deadline_when_shorter(servicer):
    from github_tool.service import _effective_timeout

    short_deadline_context = FakeContext(deadline_remaining=1.5)
    assert _effective_timeout(short_deadline_context, default_timeout_seconds=5.0) == 1.5

    no_deadline_context = FakeContext(deadline_remaining=None)
    assert _effective_timeout(no_deadline_context, default_timeout_seconds=5.0) == 5.0

    long_deadline_context = FakeContext(deadline_remaining=30.0)
    assert _effective_timeout(long_deadline_context, default_timeout_seconds=5.0) == 5.0
