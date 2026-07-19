import asyncio
import logging

import grpc

from tools import search_tool_pb2_grpc

from search_tool.config import Settings
from search_tool.db import make_session_factory
from search_tool.search_client import SearchClient
from search_tool.service import SearchToolServicer

logger = logging.getLogger(__name__)


async def serve() -> None:
    settings = Settings()
    logging.basicConfig(level=settings.log_level)

    search_client = SearchClient(api_key=settings.tavily_api_key, timeout_seconds=settings.upstream_timeout_seconds)
    session_factory = make_session_factory(settings.database_url)
    servicer = SearchToolServicer(
        search_client=search_client,
        session_factory=session_factory,
        default_timeout_seconds=settings.upstream_timeout_seconds,
    )

    server = grpc.aio.server()
    search_tool_pb2_grpc.add_SearchToolServiceServicer_to_server(servicer, server)
    server.add_insecure_port(f"[::]:{settings.grpc_port}")

    await server.start()
    logger.info("search_tool gRPC server listening on :%d", settings.grpc_port)
    try:
        await server.wait_for_termination()
    finally:
        await search_client.aclose()


def main() -> None:
    asyncio.run(serve())


if __name__ == "__main__":
    main()
