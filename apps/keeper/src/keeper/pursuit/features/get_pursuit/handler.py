"""Read one pursuit: authorize, load, fold, and read it at one moment.

Folded from the stream rather than read from a table. A pursuit's stream
is a handful of rows and this names one, so there is nothing a projection
would buy. The listing is the read that needed one.

## Why it answers with a reading rather than the aggregate

What a pursuit has spent, and which dimension has run out, are not facts
its stream holds. One dimension is the clock, so both depend on the moment
they are asked, and there is no exhaustion event for the reason
`Pursuit.exhausted_by` gives. They are worked out here, once, from the
kernel's clock, so the route and the tool report the same numbers rather
than each reading the clock for itself. Without them a pursuit that has run
out reads exactly like one waiting for its next execution to end: Running,
and quiet.

Why a held pursuit is waiting is the other thing it adds. The outcome that
holds it is the pursuit's own, but the word the thinker named for it sits
on the inquiry that round put, one hop away in Counsel. It is loaded only
while the pursuit is held, through the door closing a round already uses to
read the answer, so a pursuit that is running or stopped costs no second
read.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from keeper.counsel.aggregates.inquiry import load_inquiry
from keeper.infrastructure.kernel import Kernel
from keeper.infrastructure.logging import get_logger
from keeper.infrastructure.ports import Deny
from keeper.pursuit.aggregates.pursuit import (
    BudgetDimension,
    Pursuit,
    PursuitNotFoundError,
    load_pursuit,
)
from keeper.pursuit.features.get_pursuit.query import GetPursuit
from keeper.shared.reserved_ids import NIL_SENTINEL_ID
from keeper.shared.unauthorized import UnauthorizedError

_COMMAND_NAME = "GetPursuit"

_log = get_logger(__name__)


@dataclass(frozen=True)
class PursuitReading:
    """One pursuit, where its budget stands, and why it is waiting if it is.

    `spent` carries all seven dimensions, bounded or not, for the reason
    `Pursuit.spent` gives. `exhausted_by` is the first bounded dimension
    with nothing left, or None while every one has room.

    `held_because` is the word the holding round's thinker named for its
    conclusion. None when the pursuit is not held, and None when it is held
    by a thinker that named no word, which is a different fact the pursuit's
    `held_for` still tells apart.
    """

    pursuit: Pursuit
    spent: Mapping[BudgetDimension, int]
    exhausted_by: BudgetDimension | None
    held_because: str | None = None


class Handler(Protocol):
    """The bare handler, before the wrapping the wire module applies."""

    async def __call__(
        self,
        query: GetPursuit,
        *,
        principal_id: UUID,
        correlation_id: UUID,
        causation_id: UUID | None = None,
        surface_id: UUID = NIL_SENTINEL_ID,
    ) -> PursuitReading: ...


def bind(deps: Kernel) -> Handler:
    """Build the handler, closed over the process-wide dependencies."""

    async def handler(
        query: GetPursuit,
        *,
        principal_id: UUID,
        correlation_id: UUID,
        causation_id: UUID | None = None,
        surface_id: UUID = NIL_SENTINEL_ID,
    ) -> PursuitReading:
        _ = causation_id
        decision = await deps.authz.authorize(
            principal_id=principal_id,
            command_name=_COMMAND_NAME,
            surface_id=surface_id,
        )
        if isinstance(decision, Deny):
            _log.info(
                "get_pursuit.denied",
                command_name=_COMMAND_NAME,
                pursuit_id=str(query.pursuit_id),
                principal_id=str(principal_id),
                correlation_id=str(correlation_id),
                reason=decision.reason,
            )
            raise UnauthorizedError(decision.reason)

        pursuit = await load_pursuit(deps.event_store, query.pursuit_id)
        if pursuit is None:
            raise PursuitNotFoundError(query.pursuit_id)
        now = deps.clock.now()
        return PursuitReading(
            pursuit=pursuit,
            spent=pursuit.spent(now=now),
            exhausted_by=pursuit.exhausted_by(now=now),
            held_because=await _held_because(deps, pursuit),
        )

    return handler


async def _held_because(deps: Kernel, pursuit: Pursuit) -> str | None:
    """The word the holding round's answer named, or None."""
    holding = pursuit.holding_round
    if holding is None:
        return None
    inquiry = await load_inquiry(deps.event_store, holding.inquiry_id)
    if inquiry is None or inquiry.grounds is None:
        return None
    return inquiry.grounds.value


__all__ = ["Handler", "PursuitReading", "bind"]
