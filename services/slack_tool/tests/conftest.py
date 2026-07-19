import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from slack_tool.idempotency import IdempotencyStore
from slack_tool.models import Base
from slack_tool.service import SlackToolServicer
from slack_tool.slack_client import SlackClient

DEFAULT_TIMEOUT_SECONDS = 5.0


@pytest_asyncio.fixture
async def session_factory() -> async_sessionmaker[AsyncSession]:
    # StaticPool keeps every connection on the same in-memory SQLite
    # database — without it, each new connection would see an empty DB.
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def slack_client():
    client = SlackClient(bot_token="test-token", timeout_seconds=DEFAULT_TIMEOUT_SECONDS)
    try:
        yield client
    finally:
        await client.aclose()


@pytest.fixture
def idempotency_store(session_factory) -> IdempotencyStore:
    return IdempotencyStore(session_factory=session_factory)


@pytest.fixture
def servicer(slack_client, idempotency_store, session_factory) -> SlackToolServicer:
    return SlackToolServicer(
        slack_client=slack_client,
        idempotency_store=idempotency_store,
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
