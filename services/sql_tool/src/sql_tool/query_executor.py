import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from sql_tool.exceptions import QueryExecutionError, UpstreamTimeoutError


@dataclass
class QueryResult:
    column_names: list[str]
    rows: list[dict[str, Any]]
    truncated: bool


class QueryExecutor:
    def __init__(self, readonly_session_factory: async_sessionmaker[AsyncSession]):
        self._session_factory = readonly_session_factory

    async def execute(self, validated_query: str, max_rows: int, timeout_seconds: float) -> QueryResult:
        # Wrapping as a subquery caps how many rows we ever fetch regardless
        # of what the caller's query itself contains (ORDER BY, its own
        # LIMIT, etc.) — asking for max_rows + 1 lets us detect truncation
        # without a separate COUNT(*) round trip.
        wrapped = f"SELECT * FROM ({validated_query}) AS agent_query LIMIT :limit"
        try:
            column_names, rows = await asyncio.wait_for(
                self._run_query(wrapped, max_rows + 1), timeout=timeout_seconds
            )
        except TimeoutError as exc:
            raise UpstreamTimeoutError(f"query timed out after {timeout_seconds}s") from exc
        except DBAPIError as exc:
            raise QueryExecutionError(f"query failed: {exc.orig}") from exc

        truncated = len(rows) > max_rows
        limited_rows = rows[:max_rows]
        return QueryResult(
            column_names=column_names,
            rows=[_row_to_json_safe(row) for row in limited_rows],
            truncated=truncated,
        )

    async def _run_query(self, wrapped_sql: str, limit: int) -> tuple[list[str], list[Mapping]]:
        # The whole context manager (including session cleanup on the way
        # out) runs inside asyncio.wait_for, so a timeout still unwinds
        # __aexit__ normally instead of leaving the session half-closed.
        async with self._session_factory() as session:
            result = await session.execute(text(wrapped_sql), {"limit": limit})
            column_names = list(result.keys())
            rows = result.mappings().all()
            return column_names, rows


def _row_to_json_safe(row: Mapping) -> dict[str, Any]:
    return {key: _to_json_safe(value) for key, value in row.items()}


def _to_json_safe(value: Any) -> Any:
    # google.protobuf.Struct/Value only understand JSON's native types —
    # Decimal and date/datetime (both common in real query results) need
    # converting before Struct.update() will accept them.
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value
