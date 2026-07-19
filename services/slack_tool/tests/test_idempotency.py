from datetime import datetime, timedelta, timezone

import pytest

from slack_tool.exceptions import AlreadyInProgressError
from slack_tool.idempotency import STALE_CLAIM_AFTER_SECONDS, IdempotencyStore
from slack_tool.models import IdempotencyRecord


async def test_claim_on_fresh_key_succeeds(idempotency_store):
    claim = await idempotency_store.claim("key-1")

    assert claim.is_fresh is True
    assert claim.cached_response is None


async def test_claim_on_completed_key_returns_cached_response(idempotency_store):
    await idempotency_store.claim("key-2")
    await idempotency_store.complete("key-2", {"channel": "C123", "ts": "111.222"})

    claim = await idempotency_store.claim("key-2")

    assert claim.is_fresh is False
    assert claim.cached_response == {"channel": "C123", "ts": "111.222"}


async def test_claim_on_fresh_in_progress_key_raises_already_in_progress(idempotency_store):
    await idempotency_store.claim("key-3")  # never completed or released — simulates a concurrent, still-live request

    with pytest.raises(AlreadyInProgressError):
        await idempotency_store.claim("key-3")


async def test_stale_in_progress_claim_is_reclaimed(idempotency_store, session_factory):
    stale_cutoff = STALE_CLAIM_AFTER_SECONDS + 10
    async with session_factory() as session:
        session.add(
            IdempotencyRecord(
                idempotency_key="key-4",
                status="in_progress",
                created_at=datetime.now(timezone.utc) - timedelta(seconds=stale_cutoff),
            )
        )
        await session.commit()

    claim = await idempotency_store.claim("key-4")

    assert claim.is_fresh is True


async def test_released_claim_can_be_retried_fresh(idempotency_store):
    await idempotency_store.claim("key-5")
    await idempotency_store.release("key-5")

    claim = await idempotency_store.claim("key-5")

    assert claim.is_fresh is True
