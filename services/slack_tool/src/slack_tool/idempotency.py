from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from slack_tool.exceptions import AlreadyInProgressError
from slack_tool.models import IdempotencyRecord

# How long an "in_progress" claim is honored before being treated as
# abandoned (e.g. the process handling it crashed before finishing) and
# reclaimable by a fresh attempt. This is a best-effort mitigation for crash
# recovery, not a fully atomic compare-and-swap — a production system would
# want a single conditional UPDATE ... WHERE status='in_progress' AND
# created_at < :cutoff to close the small residual race between two
# reclaimers; that's out of scope here, but worth knowing as a real gap.
STALE_CLAIM_AFTER_SECONDS = 60


@dataclass
class Claim:
    is_fresh: bool  # True: caller won the claim and should proceed to call Slack.
    cached_response: dict[str, Any] | None = None  # Set only on a dedup hit.


class IdempotencyStore:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]):
        self._session_factory = session_factory

    async def claim(self, idempotency_key: str) -> Claim:
        """Attempts to claim idempotency_key for a fresh attempt.

        The safety guarantee comes from IdempotencyRecord.idempotency_key being a
        primary key: only one INSERT of a given key can ever succeed, enforced by the
        database itself — not by any timing assumption in this code. Every other
        outcome (dedup hit, concurrent conflict, stale reclaim) falls out of handling
        that one guaranteed fact.
        """
        async with self._session_factory() as session:
            session.add(IdempotencyRecord(idempotency_key=idempotency_key, status="in_progress"))
            try:
                await session.commit()
                return Claim(is_fresh=True)
            except IntegrityError:
                await session.rollback()

        return await self._resolve_existing_claim(idempotency_key)

    async def _resolve_existing_claim(self, idempotency_key: str) -> Claim:
        async with self._session_factory() as session:
            record = await session.get(IdempotencyRecord, idempotency_key)
            if record is None:
                # Only possible if the row was deleted between our failed
                # insert above and this read — safe to just retry the claim.
                return await self.claim(idempotency_key)

            if record.status == "completed":
                return Claim(is_fresh=False, cached_response=record.response_payload)

            if _age_seconds(record.created_at) < STALE_CLAIM_AFTER_SECONDS:
                raise AlreadyInProgressError(
                    f"a request with idempotency_key={idempotency_key!r} is already in progress"
                )

            # Stale claim — best-effort reclaim (see module note on races).
            await session.delete(record)
            await session.commit()

        return await self.claim(idempotency_key)

    async def complete(self, idempotency_key: str, response_payload: dict[str, Any]) -> None:
        async with self._session_factory() as session:
            record = await session.get(IdempotencyRecord, idempotency_key)
            record.status = "completed"
            record.response_payload = response_payload
            await session.commit()

    async def release(self, idempotency_key: str) -> None:
        """Called when the attempt failed — releases the claim so a retry with the same
        key is safely retryable, since a failed attempt never had a side effect to
        protect against duplicating."""
        async with self._session_factory() as session:
            record = await session.get(IdempotencyRecord, idempotency_key)
            if record is not None:
                await session.delete(record)
                await session.commit()


def _age_seconds(created_at: datetime) -> float:
    # SQLite (used in tests) doesn't preserve tzinfo on DateTime(timezone=True)
    # columns the way Postgres does — normalize to UTC-aware before comparing.
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - created_at).total_seconds()
