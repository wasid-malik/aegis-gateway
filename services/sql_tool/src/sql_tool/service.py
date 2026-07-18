import logging
import time
from typing import Any

import grpc
from google.protobuf import any_pb2, struct_pb2
from google.rpc import error_details_pb2, status_pb2
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from common import common_pb2
from tools import sql_tool_pb2, sql_tool_pb2_grpc

from sql_tool.exceptions import ToolError, ValidationError
from sql_tool.models import ToolCallLog
from sql_tool.query_executor import QueryExecutor
from sql_tool.sql_validation import validate_select_only

logger = logging.getLogger(__name__)

TOOL_NAME = "sql_tool"
ERROR_DOMAIN = "aegis.tools.sql.v1"

# https://github.com/grpc/grpc/blob/master/doc/statuscodes.md — the wire
# metadata key the rich error model (google.rpc.Status) travels under.
_GRPC_STATUS_DETAILS_KEY = "grpc-status-details-bin"

_TOOL_CODE_TO_GRPC_STATUS = {
    "INVALID_ARGUMENT": grpc.StatusCode.INVALID_ARGUMENT,
    "UPSTREAM_TIMEOUT": grpc.StatusCode.DEADLINE_EXCEEDED,
    "UPSTREAM_ERROR": grpc.StatusCode.UNAVAILABLE,
    "INTERNAL": grpc.StatusCode.INTERNAL,
}

_DEFAULT_MAX_ROWS = 50
_MAX_MAX_ROWS = 200


class SqlToolServicer(sql_tool_pb2_grpc.SqlToolServiceServicer):
    def __init__(
        self,
        query_executor: QueryExecutor,
        session_factory: async_sessionmaker[AsyncSession],
        default_timeout_seconds: float,
    ):
        self._query_executor = query_executor
        self._session_factory = session_factory
        self._default_timeout_seconds = default_timeout_seconds

    async def ExecuteQuery(
        self, request: sql_tool_pb2.ExecuteQueryRequest, context: grpc.aio.ServicerContext
    ) -> sql_tool_pb2.ExecuteQueryResponse:
        started = time.monotonic()
        input_payload = {"query": request.query, "max_rows": request.max_rows}
        try:
            query = validate_select_only(request.query)
            max_rows = _validate_max_rows(request.max_rows)
            timeout_seconds = _effective_timeout(context, self._default_timeout_seconds)
            result = await self._query_executor.execute(query, max_rows, timeout_seconds)
            response = sql_tool_pb2.ExecuteQueryResponse(
                column_names=result.column_names,
                rows=[_to_struct(row) for row in result.rows],
                truncated=result.truncated,
            )
        except ToolError as exc:
            await self._log_call(request.metadata, input_payload, None, "error", exc.code, started)
            await _abort(context, exc)
        else:
            await self._log_call(
                request.metadata,
                input_payload,
                {"row_count": len(result.rows), "truncated": result.truncated},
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
                    operation="ExecuteQuery",
                    input=input_payload,
                    output=output_payload,
                    status=status,
                    error_code=error_code,
                    latency_ms=latency_ms,
                )
            )
            await session.commit()


def _to_struct(row: dict[str, Any]) -> struct_pb2.Struct:
    struct = struct_pb2.Struct()
    struct.update(row)
    return struct


def _validate_max_rows(max_rows: int) -> int:
    if max_rows == 0:
        return _DEFAULT_MAX_ROWS
    if max_rows < 1 or max_rows > _MAX_MAX_ROWS:
        raise ValidationError(f"max_rows must be between 1 and {_MAX_MAX_ROWS}")
    return max_rows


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
