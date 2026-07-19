import logging
import time
from typing import Any

import grpc
from google.protobuf import any_pb2, duration_pb2
from google.rpc import error_details_pb2, status_pb2
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from common import common_pb2
from tools import search_tool_pb2, search_tool_pb2_grpc

from search_tool.exceptions import RateLimitedError, ToolError, ValidationError
from search_tool.models import ToolCallLog
from search_tool.search_client import SearchClient

logger = logging.getLogger(__name__)

TOOL_NAME = "search_tool"
ERROR_DOMAIN = "aegis.tools.search.v1"

# https://github.com/grpc/grpc/blob/master/doc/statuscodes.md — the wire
# metadata key the rich error model (google.rpc.Status) travels under.
_GRPC_STATUS_DETAILS_KEY = "grpc-status-details-bin"

_TOOL_CODE_TO_GRPC_STATUS = {
    "INVALID_ARGUMENT": grpc.StatusCode.INVALID_ARGUMENT,
    "RATE_LIMITED": grpc.StatusCode.RESOURCE_EXHAUSTED,
    "UPSTREAM_TIMEOUT": grpc.StatusCode.DEADLINE_EXCEEDED,
    "UPSTREAM_ERROR": grpc.StatusCode.UNAVAILABLE,
    "INTERNAL": grpc.StatusCode.INTERNAL,
}

_MAX_QUERY_LENGTH = 400
_DEFAULT_MAX_RESULTS = 5
_MAX_MAX_RESULTS = 20  # Tavily's own hard ceiling on result count — see search_client.py

# Tavily's 429 response documents no Retry-After header, so this is our own
# fixed policy default, not upstream guidance.
_RATE_LIMIT_RETRY_AFTER_SECONDS = 5


class SearchToolServicer(search_tool_pb2_grpc.SearchToolServiceServicer):
    def __init__(
        self,
        search_client: SearchClient,
        session_factory: async_sessionmaker[AsyncSession],
        default_timeout_seconds: float,
    ):
        self._search_client = search_client
        self._session_factory = session_factory
        self._default_timeout_seconds = default_timeout_seconds

    async def SearchWeb(
        self, request: search_tool_pb2.SearchWebRequest, context: grpc.aio.ServicerContext
    ) -> search_tool_pb2.SearchWebResponse:
        started = time.monotonic()
        input_payload = {"query": request.query, "max_results": request.max_results}
        try:
            query = _validate_query(request.query)
            max_results = _validate_max_results(request.max_results)
            timeout_seconds = _effective_timeout(context, self._default_timeout_seconds)
            items = await self._search_client.search(query, max_results, timeout_seconds)
            response = search_tool_pb2.SearchWebResponse(results=[_to_search_result(item) for item in items])
        except ToolError as exc:
            await self._log_call(request.metadata, input_payload, None, "error", exc.code, started)
            await _abort(context, exc)
        else:
            await self._log_call(
                request.metadata,
                input_payload,
                {"result_count": len(response.results)},
                "success",
                None,
                started,
            )
            return response

    async def _log_call(
        self,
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
                    operation="SearchWeb",
                    input=input_payload,
                    output=output_payload,
                    status=status,
                    error_code=error_code,
                    latency_ms=latency_ms,
                )
            )
            await session.commit()


def _to_search_result(item: dict[str, Any]) -> search_tool_pb2.SearchResult:
    return search_tool_pb2.SearchResult(
        title=item.get("title", ""),
        url=item.get("url", ""),
        snippet=item.get("content", ""),
        score=item.get("score", 0.0),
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


def _effective_timeout(context: grpc.aio.ServicerContext, default_timeout_seconds: float) -> float:
    remaining = context.time_remaining()
    if remaining is None:
        return default_timeout_seconds
    return min(remaining, default_timeout_seconds)


async def _abort(context: grpc.aio.ServicerContext, exc: ToolError) -> None:
    grpc_code = _TOOL_CODE_TO_GRPC_STATUS.get(exc.code, grpc.StatusCode.INTERNAL)

    error_info = any_pb2.Any()
    error_info.Pack(error_details_pb2.ErrorInfo(reason=exc.code, domain=ERROR_DOMAIN))
    details = [error_info]

    if isinstance(exc, RateLimitedError):
        retry_info = any_pb2.Any()
        retry_info.Pack(
            error_details_pb2.RetryInfo(retry_delay=duration_pb2.Duration(seconds=_RATE_LIMIT_RETRY_AFTER_SECONDS))
        )
        details.append(retry_info)

    rich_status = status_pb2.Status(code=grpc_code.value[0], message=exc.message, details=details)

    await context.abort(
        grpc_code,
        exc.message,
        trailing_metadata=((_GRPC_STATUS_DETAILS_KEY, rich_status.SerializeToString()),),
    )
