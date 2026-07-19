import logging
import time
from typing import Any

import grpc
from google.protobuf import any_pb2, duration_pb2
from google.rpc import error_details_pb2, status_pb2
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from common import common_pb2
from tools import slack_tool_pb2, slack_tool_pb2_grpc

from slack_tool.exceptions import RateLimitedError, ToolError, ValidationError
from slack_tool.idempotency import IdempotencyStore
from slack_tool.models import ToolCallLog
from slack_tool.slack_client import SlackClient

logger = logging.getLogger(__name__)

TOOL_NAME = "slack_tool"
ERROR_DOMAIN = "aegis.tools.slack.v1"

# https://github.com/grpc/grpc/blob/master/doc/statuscodes.md — the wire
# metadata key the rich error model (google.rpc.Status) travels under.
_GRPC_STATUS_DETAILS_KEY = "grpc-status-details-bin"

_TOOL_CODE_TO_GRPC_STATUS = {
    "INVALID_ARGUMENT": grpc.StatusCode.INVALID_ARGUMENT,
    "NOT_FOUND": grpc.StatusCode.NOT_FOUND,
    "RATE_LIMITED": grpc.StatusCode.RESOURCE_EXHAUSTED,
    "ALREADY_IN_PROGRESS": grpc.StatusCode.ABORTED,
    "UPSTREAM_TIMEOUT": grpc.StatusCode.DEADLINE_EXCEEDED,
    "UPSTREAM_ERROR": grpc.StatusCode.UNAVAILABLE,
    "INTERNAL": grpc.StatusCode.INTERNAL,
}

_MAX_TEXT_LENGTH = 4000


class SlackToolServicer(slack_tool_pb2_grpc.SlackToolServiceServicer):
    def __init__(
        self,
        slack_client: SlackClient,
        idempotency_store: IdempotencyStore,
        session_factory: async_sessionmaker[AsyncSession],
        default_timeout_seconds: float,
    ):
        self._slack_client = slack_client
        self._idempotency_store = idempotency_store
        self._session_factory = session_factory
        self._default_timeout_seconds = default_timeout_seconds

    async def PostMessage(
        self, request: slack_tool_pb2.PostMessageRequest, context: grpc.aio.ServicerContext
    ) -> slack_tool_pb2.PostMessageResponse:
        started = time.monotonic()
        input_payload = {
            "channel": request.channel,
            "text": request.text,
            "idempotency_key": request.idempotency_key,
        }
        try:
            channel = _validate_channel(request.channel)
            text = _validate_text(request.text)
            idempotency_key = _validate_idempotency_key(request.idempotency_key)
            timeout_seconds = _effective_timeout(context, self._default_timeout_seconds)

            claim = await self._idempotency_store.claim(idempotency_key)
            if not claim.is_fresh:
                response = slack_tool_pb2.PostMessageResponse(
                    channel=claim.cached_response["channel"],
                    ts=claim.cached_response["ts"],
                    deduplicated=True,
                )
            else:
                try:
                    result = await self._slack_client.post_message(channel, text, timeout_seconds)
                except ToolError:
                    await self._idempotency_store.release(idempotency_key)
                    raise
                response_payload = {"channel": result.get("channel", channel), "ts": result.get("ts", "")}
                await self._idempotency_store.complete(idempotency_key, response_payload)
                response = slack_tool_pb2.PostMessageResponse(
                    channel=response_payload["channel"],
                    ts=response_payload["ts"],
                    deduplicated=False,
                )
        except ToolError as exc:
            await self._log_call(request.metadata, input_payload, None, "error", exc.code, started)
            await _abort(context, exc)
        else:
            await self._log_call(
                request.metadata,
                input_payload,
                {"ts": response.ts, "deduplicated": response.deduplicated},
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
                    operation="PostMessage",
                    input=input_payload,
                    output=output_payload,
                    status=status,
                    error_code=error_code,
                    latency_ms=latency_ms,
                )
            )
            await session.commit()


def _validate_channel(channel: str) -> str:
    channel = channel.strip()
    if not channel:
        raise ValidationError("channel must not be empty")
    return channel


def _validate_text(text: str) -> str:
    if not text.strip():
        raise ValidationError("text must not be empty")
    if len(text) > _MAX_TEXT_LENGTH:
        raise ValidationError(f"text must not exceed {_MAX_TEXT_LENGTH} characters")
    return text


def _validate_idempotency_key(idempotency_key: str) -> str:
    idempotency_key = idempotency_key.strip()
    if not idempotency_key:
        raise ValidationError("idempotency_key must not be empty")
    return idempotency_key


def _effective_timeout(context: grpc.aio.ServicerContext, default_timeout_seconds: float) -> float:
    remaining = context.time_remaining()
    if remaining is None:
        return default_timeout_seconds
    return min(remaining, default_timeout_seconds)


async def _abort(context: grpc.aio.ServicerContext, exc: ToolError) -> None:
    grpc_code = _TOOL_CODE_TO_GRPC_STATUS.get(exc.code, grpc.StatusCode.INTERNAL)

    error_info = any_pb2.Any()
    error_info.Pack(error_details_pb2.ErrorInfo(reason=exc.code, domain=ERROR_DOMAIN))
    details: list[Any] = [error_info]

    if isinstance(exc, RateLimitedError):
        retry_info = any_pb2.Any()
        retry_info.Pack(error_details_pb2.RetryInfo(retry_delay=duration_pb2.Duration(seconds=exc.retry_after_seconds)))
        details.append(retry_info)

    rich_status = status_pb2.Status(code=grpc_code.value[0], message=exc.message, details=details)

    await context.abort(
        grpc_code,
        exc.message,
        trailing_metadata=((_GRPC_STATUS_DETAILS_KEY, rich_status.SerializeToString()),),
    )
