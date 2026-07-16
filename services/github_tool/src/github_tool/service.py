import logging
import re
import time

import grpc
from google.protobuf import any_pb2
from google.rpc import error_details_pb2, status_pb2
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from common import common_pb2
from tools import github_tool_pb2, github_tool_pb2_grpc

from github_tool.exceptions import ToolError, ValidationError
from github_tool.github_client import GithubClient
from github_tool.models import ToolCallLog

logger = logging.getLogger(__name__)

TOOL_NAME = "github_tool"
ERROR_DOMAIN = "aegis.tools.github.v1"

# https://github.com/grpc/grpc/blob/master/doc/statuscodes.md — the wire
# metadata key the rich error model (google.rpc.Status) travels under.
_GRPC_STATUS_DETAILS_KEY = "grpc-status-details-bin"

_TOOL_CODE_TO_GRPC_STATUS = {
    "INVALID_ARGUMENT": grpc.StatusCode.INVALID_ARGUMENT,
    "NOT_FOUND": grpc.StatusCode.NOT_FOUND,
    "UPSTREAM_TIMEOUT": grpc.StatusCode.DEADLINE_EXCEEDED,
    "UPSTREAM_ERROR": grpc.StatusCode.UNAVAILABLE,
    "INTERNAL": grpc.StatusCode.INTERNAL,
}

_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_MAX_QUERY_LENGTH = 256
_DEFAULT_MAX_RESULTS = 10
_MAX_MAX_RESULTS = 50


class GithubToolServicer(github_tool_pb2_grpc.GithubToolServiceServicer):
    def __init__(
        self,
        github_client: GithubClient,
        session_factory: async_sessionmaker[AsyncSession],
        default_timeout_seconds: float,
    ):
        self._github_client = github_client
        self._session_factory = session_factory
        self._default_timeout_seconds = default_timeout_seconds

    async def SearchRepositories(
        self, request: github_tool_pb2.SearchRepositoriesRequest, context: grpc.aio.ServicerContext
    ) -> github_tool_pb2.SearchRepositoriesResponse:
        started = time.monotonic()
        input_payload = {"query": request.query, "max_results": request.max_results}
        try:
            query = _validate_query(request.query)
            max_results = _validate_max_results(request.max_results)
            timeout_seconds = _effective_timeout(context, self._default_timeout_seconds)
            items = await self._github_client.search_repositories(query, max_results, timeout_seconds)
            response = github_tool_pb2.SearchRepositoriesResponse(
                repositories=[_to_repository(item) for item in items]
            )
        except ToolError as exc:
            await self._log_call(
                "SearchRepositories", request.metadata, input_payload, None, "error", exc.code, started
            )
            await _abort(context, exc)
        else:
            await self._log_call(
                "SearchRepositories",
                request.metadata,
                input_payload,
                {"count": len(response.repositories)},
                "success",
                None,
                started,
            )
            return response

    async def GetIssue(
        self, request: github_tool_pb2.GetIssueRequest, context: grpc.aio.ServicerContext
    ) -> github_tool_pb2.GetIssueResponse:
        started = time.monotonic()
        input_payload = {
            "owner": request.owner,
            "repo": request.repo,
            "issue_number": request.issue_number,
        }
        try:
            owner = _validate_owner(request.owner)
            repo = _validate_repo(request.repo)
            issue_number = _validate_issue_number(request.issue_number)
            timeout_seconds = _effective_timeout(context, self._default_timeout_seconds)
            issue = await self._github_client.get_issue(owner, repo, issue_number, timeout_seconds)
            response = github_tool_pb2.GetIssueResponse(
                number=issue.get("number", 0),
                title=issue.get("title", ""),
                state=issue.get("state", ""),
                body=issue.get("body") or "",
                url=issue.get("html_url", ""),
            )
        except ToolError as exc:
            await self._log_call("GetIssue", request.metadata, input_payload, None, "error", exc.code, started)
            await _abort(context, exc)
        else:
            await self._log_call(
                "GetIssue",
                request.metadata,
                input_payload,
                {"number": response.number, "state": response.state},
                "success",
                None,
                started,
            )
            return response

    async def _log_call(
        self,
        operation: str,
        metadata: common_pb2.RequestMetadata,
        input_payload: dict,
        output_payload: dict | None,
        status: str,
        error_code: str | None,
        started: float,
    ) -> None:
        latency_ms = int((time.monotonic() - started) * 1000)
        async with self._session_factory() as session:
            session.add(
                ToolCallLog(
                    task_id=metadata.task_id or None,
                    tool_name=TOOL_NAME,
                    operation=operation,
                    input=input_payload,
                    output=output_payload,
                    status=status,
                    error_code=error_code,
                    latency_ms=latency_ms,
                )
            )
            await session.commit()


def _to_repository(item: dict) -> github_tool_pb2.Repository:
    return github_tool_pb2.Repository(
        full_name=item.get("full_name", ""),
        description=item.get("description") or "",
        stars=item.get("stargazers_count", 0),
        url=item.get("html_url", ""),
    )


def _validate_query(query: str) -> str:
    query = query.strip()
    if not query:
        raise ValidationError("query must not be empty")
    if len(query) > _MAX_QUERY_LENGTH:
        raise ValidationError(f"query must not exceed {_MAX_QUERY_LENGTH} characters")
    return query


def _validate_max_results(max_results: int) -> int:
    if max_results == 0:
        return _DEFAULT_MAX_RESULTS
    if max_results < 1 or max_results > _MAX_MAX_RESULTS:
        raise ValidationError(f"max_results must be between 1 and {_MAX_MAX_RESULTS}")
    return max_results


def _validate_owner(owner: str) -> str:
    if not _OWNER_RE.match(owner):
        raise ValidationError("owner is not a valid GitHub username/organization")
    return owner


def _validate_repo(repo: str) -> str:
    if not _REPO_RE.match(repo):
        raise ValidationError("repo is not a valid GitHub repository name")
    return repo


def _validate_issue_number(issue_number: int) -> int:
    if issue_number <= 0:
        raise ValidationError("issue_number must be a positive integer")
    return issue_number


def _effective_timeout(context: grpc.aio.ServicerContext, default_timeout_seconds: float) -> float:
    remaining = context.time_remaining()
    if remaining is None:
        return default_timeout_seconds
    return min(remaining, default_timeout_seconds)


async def _abort(context: grpc.aio.ServicerContext, exc: ToolError) -> None:
    grpc_code = _TOOL_CODE_TO_GRPC_STATUS.get(exc.code, grpc.StatusCode.INTERNAL)

    error_info = any_pb2.Any()
    error_info.Pack(error_details_pb2.ErrorInfo(reason=exc.code, domain=ERROR_DOMAIN))
    rich_status = status_pb2.Status(code=grpc_code.value[0], message=exc.message, details=[error_info])

    await context.abort(
        grpc_code,
        exc.message,
        trailing_metadata=((_GRPC_STATUS_DETAILS_KEY, rich_status.SerializeToString()),),
    )
