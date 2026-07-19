import asyncio
import logging

import grpc

from tools import slack_tool_pb2_grpc

from slack_tool.config import Settings
from slack_tool.db import make_session_factory
from slack_tool.idempotency import IdempotencyStore
from slack_tool.service import SlackToolServicer
from slack_tool.slack_client import SlackClient

logger = logging.getLogger(__name__)


async def serve() -> None:
    settings = Settings()
    logging.basicConfig(level=settings.log_level)

    slack_client = SlackClient(bot_token=settings.slack_bot_token, timeout_seconds=settings.upstream_timeout_seconds)
    session_factory = make_session_factory(settings.database_url)
    idempotency_store = IdempotencyStore(session_factory=session_factory)
    servicer = SlackToolServicer(
        slack_client=slack_client,
        idempotency_store=idempotency_store,
        session_factory=session_factory,
        default_timeout_seconds=settings.upstream_timeout_seconds,
    )

    server = grpc.aio.server()
    slack_tool_pb2_grpc.add_SlackToolServiceServicer_to_server(servicer, server)
    server.add_insecure_port(f"[::]:{settings.grpc_port}")

    await server.start()
    logger.info("slack_tool gRPC server listening on :%d", settings.grpc_port)
    try:
        await server.wait_for_termination()
    finally:
        await slack_client.aclose()


def main() -> None:
    asyncio.run(serve())


if __name__ == "__main__":
    main()
