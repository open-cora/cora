"""Adopt the proposal under the pursuit: load, authorize at its beamline, compose, append once.

The same write a round's close makes when its answer proposes something,
without the round. Four streams across three bounded contexts: the
procedure and the execution Execution composes, the proposal Counsel
records as adopted, and the pursuit that authorized it.

## Why this is in Pursuit and not an argument to adoption

Because the dependency cannot point the other way. Counsel's adopting
slice could take a pursuit's id only by reading a pursuit, and this context
may read Counsel while Counsel may not read it: a pursuit is why something
ran, and the context recording what ran must not ask about its own cause.

## What it shares with a round's close

Everything but the pursuit's own event. `adopt_under` loads the proposal
and its operations, refuses a run naming a place the pursuit does not
authorize, composes the runs at the pursuit's beamline over its scopes and
decides the proposal's adoption, and hands the appends back. This handler
decides `PursuitProposalAdopted` beside them, where the close decides its
round. Whether the pursuit is running and has budget left is this slice's
decider, after composing, because the event it decides cites the execution
composed.

## Authorized at the pursuit's beamline

The beamline is on the pursuit, so the handler reads the pursuit before it
authorizes and asks about the beamline it read, the order withdrawing a
pursuit takes. A principal fenced to one beamline cannot adopt under a
pursuit at another. `tests/architecture/test_beamline_commands_are_scoped.py`
names this slice, so the beamline cannot quietly drop out of the
authorization.

## What one transaction buys

The four appends land together or not at all, so there is no window in
which a beamline runs work the pursuit has not counted, or a proposal is
adopted under a pursuit whose record does not say so. Both the proposal and
the pursuit are appended at the versions folded here: two callers adopting
one proposal, or two adoptions racing past the last of a budget, both fold
the same state, and the store lets one through.

A retry is refused rather than replayed, and needs no key to be. The
proposal is no longer open the second time, so Counsel refuses it before
anything is written.
"""

from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from keeper.infrastructure.kernel import Kernel
from keeper.infrastructure.logging import get_logger
from keeper.infrastructure.ports import Deny
from keeper.infrastructure.ports.event_store import NewEvent, StreamAppend
from keeper.infrastructure.slices.envelope import to_new_event
from keeper.pursuit.adopting import adopt_under
from keeper.pursuit.aggregates.pursuit import (
    PURSUIT_STREAM_TYPE,
    PursuitNotFoundError,
    PursuitProposalCannotBeAdoptedError,
    load_pursuit_with_version,
    to_payload,
)
from keeper.pursuit.features.adopt_pursuit_proposal.command import AdoptPursuitProposal
from keeper.pursuit.features.adopt_pursuit_proposal.decider import decide
from keeper.shared.reserved_ids import NIL_SENTINEL_ID
from keeper.shared.unauthorized import UnauthorizedError

_COMMAND_NAME = "AdoptPursuitProposal"

_log = get_logger(__name__)


class Handler(Protocol):
    """The bare handler, before the wrapping the wire module applies."""

    async def __call__(
        self,
        command: AdoptPursuitProposal,
        *,
        principal_id: UUID,
        correlation_id: UUID,
        causation_id: UUID | None = None,
        surface_id: UUID = NIL_SENTINEL_ID,
    ) -> UUID: ...


def bind(deps: Kernel) -> Handler:
    """Build the handler, closed over the process-wide dependencies."""

    async def handler(
        command: AdoptPursuitProposal,
        *,
        principal_id: UUID,
        correlation_id: UUID,
        causation_id: UUID | None = None,
        surface_id: UUID = NIL_SENTINEL_ID,
    ) -> UUID:
        pursuit, pursuit_version = await load_pursuit_with_version(
            deps.event_store, command.pursuit_id
        )
        if pursuit is None:
            raise PursuitNotFoundError(command.pursuit_id)

        decision = await deps.authz.authorize(
            principal_id=principal_id,
            command_name=_COMMAND_NAME,
            surface_id=surface_id,
            beamline=pursuit.beamline.value,
        )
        if isinstance(decision, Deny):
            _log.info(
                "adopt_pursuit_proposal.denied",
                command_name=_COMMAND_NAME,
                pursuit_id=str(command.pursuit_id),
                proposal_id=str(command.proposal_id),
                principal_id=str(principal_id),
                correlation_id=str(correlation_id),
                reason=decision.reason,
            )
            raise UnauthorizedError(decision.reason)

        now = deps.clock.now()

        def envelope(event_type: str, payload: dict[str, Any], occurred_at: datetime) -> NewEvent:
            return to_new_event(
                event_type=event_type,
                payload=payload,
                occurred_at=occurred_at,
                event_id=deps.id_generator.new_id(),
                command_name=_COMMAND_NAME,
                correlation_id=correlation_id,
                causation_id=causation_id,
                principal_id=principal_id,
            )

        execution_id, work = await adopt_under(
            deps,
            pursuit,
            command.proposal_id,
            refuse=lambda reason: PursuitProposalCannotBeAdoptedError(
                command.pursuit_id, command.proposal_id, reason
            ),
            now=now,
            envelope=envelope,
        )
        authorized = decide(pursuit, command, dispatched_id=execution_id, now=now)

        await deps.event_store.append_streams(
            [
                *work,
                StreamAppend(
                    stream_type=PURSUIT_STREAM_TYPE,
                    stream_id=command.pursuit_id,
                    expected_version=pursuit_version,
                    events=[
                        envelope(type(event).__name__, to_payload(event), event.occurred_at)
                        for event in authorized
                    ],
                ),
            ]
        )

        _log.info(
            "adopt_pursuit_proposal.success",
            command_name=_COMMAND_NAME,
            pursuit_id=str(command.pursuit_id),
            proposal_id=str(command.proposal_id),
            execution_id=str(execution_id),
            beamline=pursuit.beamline.value,
            principal_id=str(principal_id),
            correlation_id=str(correlation_id),
        )
        return execution_id

    return handler


__all__ = ["Handler", "bind"]
