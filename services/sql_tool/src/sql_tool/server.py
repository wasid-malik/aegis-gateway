import asyncio
import logging

import grpc

from tools import sql_tool_pb2_grpc

from sql_tool.config import Settings
from sql_tool.db import make_session_factory
from sql_tool.query_executor import QueryExecutor
from sql_tool.service import SqlToolServicer

logger = logging.getLogger(__name__)


async def serve() -> None:
    settings = Settings()
    logging.basicConfig(level=settings.log_level)

    # Two separate engines/roles: session_factory (elevated) owns
    # tool_call_log; readonly_session_factory (sql_tool_readonly role) is the
    # only thing that ever executes a caller-supplied query.
    session_factory = make_session_factory(settings.database_url)
    readonly_session_factory = make_session_factory(settings.readonly_database_url)

    query_executor = QueryExecutor(readonly_session_factory=readonly_session_factory)
    servicer = SqlToolServicer(
        query_executor=query_executor,
        session_factory=session_factory,
        default_timeout_seconds=settings.upstream_timeout_seconds,
    )

    server = grpc.aio.server()
    sql_tool_pb2_grpc.add_SqlToolServiceServicer_to_server(servicer, server)
    server.add_insecure_port(f"[::]:{settings.grpc_port}")

    await server.start()
    logger.info("sql_tool gRPC server listening on :%d", settings.grpc_port)
    await server.wait_for_termination()


def main() -> None:
    asyncio.run(serve())


if __name__ == "__main__":
    main()
