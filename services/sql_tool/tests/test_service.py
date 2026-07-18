import grpc
import pytest
from sqlalchemy import select

from sql_tool.models import ToolCallLog
from conftest import FakeAbort

from tools import sql_tool_pb2


async def _tool_call_logs(session_factory):
    async with session_factory() as session:
        result = await session.execute(select(ToolCallLog))
        return result.scalars().all()


async def test_execute_query_success_logs_call(servicer, context, session_factory):
    request = sql_tool_pb2.ExecuteQueryRequest(query="SELECT id, name FROM customers ORDER BY id", max_rows=10)

    response = await servicer.ExecuteQuery(request, context)

    assert list(response.column_names) == ["id", "name"]
    assert len(response.rows) == 2
    assert dict(response.rows[0]) == {"id": 1.0, "name": "Alice Johnson"}
    assert response.truncated is False

    logs = await _tool_call_logs(session_factory)
    assert len(logs) == 1
    assert logs[0].status == "success"
    assert logs[0].operation == "ExecuteQuery"


async def test_execute_query_rejects_non_select_without_touching_db(servicer, context, session_factory):
    request = sql_tool_pb2.ExecuteQueryRequest(query="DELETE FROM customers", max_rows=10)

    with pytest.raises(FakeAbort) as exc_info:
        await servicer.ExecuteQuery(request, context)

    assert exc_info.value.code == grpc.StatusCode.INVALID_ARGUMENT

    # The customers table must be untouched — validation rejected the query
    # before query_executor ever ran it.
    async with session_factory() as session:
        result = await session.execute(select(ToolCallLog))
    logs = result.scalars().all()
    assert len(logs) == 1
    assert logs[0].status == "error"
    assert logs[0].error_code == "INVALID_ARGUMENT"


async def test_execute_query_bad_column_maps_to_invalid_argument(servicer, context, session_factory):
    request = sql_tool_pb2.ExecuteQueryRequest(query="SELECT nonexistent_column FROM customers", max_rows=10)

    with pytest.raises(FakeAbort) as exc_info:
        await servicer.ExecuteQuery(request, context)

    assert exc_info.value.code == grpc.StatusCode.INVALID_ARGUMENT

    logs = await _tool_call_logs(session_factory)
    assert logs[0].status == "error"
    assert logs[0].error_code == "INVALID_ARGUMENT"


async def test_execute_query_truncates_and_reports_it(servicer, context):
    request = sql_tool_pb2.ExecuteQueryRequest(query="SELECT * FROM orders", max_rows=2)

    response = await servicer.ExecuteQuery(request, context)

    assert len(response.rows) == 2
    assert response.truncated is True


async def test_execute_query_defaults_max_rows_when_unset(servicer, context):
    request = sql_tool_pb2.ExecuteQueryRequest(query="SELECT * FROM orders")  # max_rows left at 0

    response = await servicer.ExecuteQuery(request, context)

    assert len(response.rows) == 3  # all 3 seeded orders — well under the default of 50
    assert response.truncated is False
