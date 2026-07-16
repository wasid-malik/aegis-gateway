import asyncio
import logging

import grpc

from tools import github_tool_pb2_grpc

from github_tool.config import Settings
from github_tool.db import make_session_factory
from github_tool.github_client import GithubClient
from github_tool.service import GithubToolServicer

logger = logging.getLogger(__name__)


async def serve() -> None:
    settings = Settings()
    logging.basicConfig(level=settings.log_level)

    github_client = GithubClient(token=settings.github_token, timeout_seconds=settings.upstream_timeout_seconds)
    session_factory = make_session_factory(settings.database_url)
    servicer = GithubToolServicer(
        github_client=github_client,
        session_factory=session_factory,
        default_timeout_seconds=settings.upstream_timeout_seconds,
    )

    server = grpc.aio.server()
    github_tool_pb2_grpc.add_GithubToolServiceServicer_to_server(servicer, server)
    server.add_insecure_port(f"[::]:{settings.grpc_port}")

    await server.start()
    logger.info("github_tool gRPC server listening on :%d", settings.grpc_port)
    try:
        await server.wait_for_termination()
    finally:
        await github_client.aclose()


def main() -> None:
    asyncio.run(serve())


if __name__ == "__main__":
    main()
