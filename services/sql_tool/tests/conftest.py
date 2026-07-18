from datetime import date

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from sql_tool.models import Base, Customer, Order, Product
from sql_tool.query_executor import QueryExecutor
from sql_tool.service import SqlToolServicer

DEFAULT_TIMEOUT_SECONDS = 5.0


@pytest_asyncio.fixture
async def session_factory() -> async_sessionmaker[AsyncSession]:
    # StaticPool keeps every connection on the same in-memory SQLite
    # database — without it, each new connection would see an empty DB.
    # Note: SQLite has no user/role/GRANT system, so this fixture stands in
    # for *both* the elevated and readonly Postgres roles in tests — the
    # actual privilege-separation boundary can only be verified live against
    # real Postgres (see the project's verification notes).
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        session.add_all(
            [
                Customer(id=1, name="Alice Johnson", email="alice@example.com"),
                Customer(id=2, name="Bob Smith", email="bob@example.com"),
            ]
        )
        session.add_all(
            [
                Product(id=1, name="Wireless Mouse", price=24.99, category="Electronics"),
                Product(id=2, name="Standing Desk", price=349.00, category="Furniture"),
            ]
        )
        session.add_all(
            [
                Order(id=1, customer_id=1, product_id=1, quantity=2, order_date=date(2026, 1, 5)),
                Order(id=2, customer_id=1, product_id=2, quantity=1, order_date=date(2026, 1, 10)),
                Order(id=3, customer_id=2, product_id=1, quantity=1, order_date=date(2026, 2, 1)),
            ]
        )
        await session.commit()

    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
def query_executor(session_factory) -> QueryExecutor:
    return QueryExecutor(readonly_session_factory=session_factory)


@pytest.fixture
def servicer(query_executor, session_factory) -> SqlToolServicer:
    return SqlToolServicer(
        query_executor=query_executor,
        session_factory=session_factory,
        default_timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
    )


class FakeAbort(Exception):
    def __init__(self, code, details, trailing_metadata):
        super().__init__(details)
        self.code = code
        self.details = details
        self.trailing_metadata = trailing_metadata


class FakeContext:
    """Minimal stand-in for grpc.aio.ServicerContext, just what service.py uses."""

    def __init__(self, deadline_remaining: float | None = None):
        self._deadline_remaining = deadline_remaining

    def time_remaining(self) -> float | None:
        return self._deadline_remaining

    async def abort(self, code, details: str = "", trailing_metadata=()):
        raise FakeAbort(code, details, trailing_metadata)


@pytest.fixture
def context() -> FakeContext:
    return FakeContext()
