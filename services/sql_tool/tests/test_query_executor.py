import asyncio

import pytest

from sql_tool.exceptions import QueryExecutionError, UpstreamTimeoutError
from sql_tool.query_executor import QueryExecutor


async def test_execute_runs_a_join_against_seeded_data(query_executor):
    query = (
        "SELECT c.name AS customer_name, SUM(p.price * o.quantity) AS total_spend "
        "FROM orders o "
        "JOIN customers c ON c.id = o.customer_id "
        "JOIN products p ON p.id = o.product_id "
        "GROUP BY c.name ORDER BY c.name"
    )

    result = await query_executor.execute(query, max_rows=50, timeout_seconds=5.0)

    assert result.column_names == ["customer_name", "total_spend"]
    assert result.rows == [
        {"customer_name": "Alice Johnson", "total_spend": 398.98},
        {"customer_name": "Bob Smith", "total_spend": 24.99},
    ]
    assert result.truncated is False


async def test_execute_truncates_when_max_rows_exceeded(query_executor):
    result = await query_executor.execute("SELECT * FROM orders", max_rows=2, timeout_seconds=5.0)

    assert len(result.rows) == 2
    assert result.truncated is True


async def test_execute_does_not_truncate_when_exactly_max_rows(query_executor):
    result = await query_executor.execute("SELECT * FROM orders", max_rows=3, timeout_seconds=5.0)

    assert len(result.rows) == 3
    assert result.truncated is False


async def test_execute_raises_query_execution_error_for_bad_column(query_executor):
    with pytest.raises(QueryExecutionError):
        await query_executor.execute("SELECT nonexistent_column FROM customers", max_rows=10, timeout_seconds=5.0)


async def test_execute_raises_upstream_timeout_error():
    # A fake session whose execute() never resolves within the timeout —
    # tests our own asyncio.wait_for wrapping/exception translation
    # deterministically, rather than depending on how long a real "slow"
    # SQL query happens to take (which is what the live Docker verification
    # against a real cross join is for).
    class _SlowSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc_info):
            return False

        async def execute(self, *args, **kwargs):
            await asyncio.sleep(10)

    class _SlowSessionFactory:
        def __call__(self):
            return _SlowSession()

    executor = QueryExecutor(readonly_session_factory=_SlowSessionFactory())

    with pytest.raises(UpstreamTimeoutError):
        await executor.execute("SELECT 1", max_rows=10, timeout_seconds=0.05)
