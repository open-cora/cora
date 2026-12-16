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
So the pursuit adopts, calling Counsel's decider for the proposal's arm and
Execution's seam for the work, which is how a round's close already does it.

## Where the beamline and the scopes come from

The pursuit, and nowhere else. They are the two facts a person stated when
they approved it, so the command carries neither, and the bound handed to
the composing seam is the pursuit's devices with `drives_no_device` passed
as `False`, for the reason the round's close gives: a pursuit cannot claim
that a run drives nothing, though an operation declared to drive none
composes with no scopes whatever the pursuit's are.

## Authorized at the pursuit's beamline

The beamline is on the pursuit, so the handler reads the pursuit before it
authorizes and asks about the beamline it read, the order withdrawing a
pursuit takes. A principal fenced to one beamline cannot adopt under a
pursuit at another. `tests/architecture/test_beamline_commands_are_scoped.py`
names this slice, so the beamline cannot quietly drop out of the
authorization.

## The places are checked before anything is composed

Every run's places are read through its operation's declared place use and
checked against the pursuit's by `unauthorized_place`, the rule a round's
close applies, so a plan a round could not dispatch cannot be adopted here
either. It comes first because it needs nothing loaded beyond the
operations, and a plan naming a place nobody authorized has nothing to
compose. Whether the pursuit is running and has budget left is the
decider's, after composing, because the event it decides cites the
execution composed.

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

from keeper.counsel.aggregates.proposal import (
    PROPOSAL_STREAM_TYPE,
    ProposalNotFoundError,
    load_proposal_with_version,
)
from keeper.counsel.aggregates.proposal import to_payload as proposal_payload
from keeper.counsel.features.adopt_proposal import AdoptProposal
from keeper.counsel.features.adopt_proposal import decide as decide_adoption
from keeper.execution.aggregates.operation import (
    Operation,
    OperationNotFoundError,
    load_operation,
)
from keeper.execution.composing import compose_runs
from keeper.execution.resolving import resolve_setups
from keeper.infrastructure.kernel import Kernel
from keeper.infrastructure.logging import get_logger
from keeper.infrastructure.ports import Deny
from keeper.infrastructure.ports.event_store import NewEvent, StreamAppend
from keeper.infrastructure.slices.envelope import to_new_event
from keeper.pursuit.aggregates.pursuit import (
    PURSUIT_STREAM_TYPE,
    PursuitNotFoundError,
    PursuitProposalCannotBeAdoptedError,
    load_pursuit_with_version,
    to_payload,
)
from keeper.pursuit.features.adopt_pursuit_proposal.command import AdoptPursuitProposal
from keeper.pursuit.features.adopt_pursuit_proposal.decider import decide
from keeper.pursuit.placing import unauthorized_place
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

        proposal, proposal_version = await load_proposal_with_version(
            deps.event_store, command.proposal_id
        )
        if proposal is None:
            raise ProposalNotFoundError(command.proposal_id)
        loaded: dict[UUID, Operation] = {}
        for proposed in proposal.runs:
            if proposed.operation_id not in loaded:
                operation = await load_operation(deps.event_store, proposed.operation_id)
                if operation is None:
                    raise OperationNotFoundError(proposed.operation_id)
                loaded[proposed.operation_id] = operation
        runs = [(loaded[proposed.operation_id], proposed.parameters) for proposed in proposal.runs]
        refusal = unauthorized_place(pursuit, runs)
        if refusal is not None:
            raise PursuitProposalCannotBeAdoptedError(
                command.pursuit_id, command.proposal_id, refusal
            )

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

        beamline = pursuit.beamline.value
        setups = await resolve_setups(deps, beamline=beamline, runs=runs)
        composed = compose_runs(
            runs=runs,
            beamline=beamline,
            scopes=pursuit.scopes,
            drives_no_device=False,
            setups=setups,
            now=now,
            new_id=deps.id_generator.new_id,
            envelope=envelope,
        )
        adoption = decide_adoption(
            proposal,
            AdoptProposal(
                proposal_id=command.proposal_id,
                beamline=beamline,
                scopes=pursuit.scopes,
                drives_no_device=False,
            ),
            execution_id=composed.execution_id,
            step_id=composed.step_ids[0],
            now=now,
        )
        authorized = decide(
            pursuit,
            command,
            dispatched_id=composed.execution_id,
            now=now,
        )

        await deps.event_store.append_streams(
            [
                *composed.appends,
                StreamAppend(
                    stream_type=PROPOSAL_STREAM_TYPE,
                    stream_id=command.proposal_id,
                    expected_version=proposal_version,
                    events=[
                        envelope(type(event).__name__, proposal_payload(event), event.occurred_at)
                        for event in adoption
                    ],
                ),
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
            execution_id=str(composed.execution_id),
            run_count=len(runs),
            beamline=beamline,
            principal_id=str(principal_id),
            correlation_id=str(correlation_id),
        )
        return composed.execution_id

    return handler


__all__ = ["Handler", "bind"]
