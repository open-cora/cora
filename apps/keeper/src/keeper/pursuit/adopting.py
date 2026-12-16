"""Adopt a proposal on a pursuit's authority, and hand back every append but the pursuit's.

Two callers, and they are why this is here rather than in either of them.
Closing a round on a proposal and adopting a proposal under a pursuit do
the same work once they know which proposal: load it and its operations,
check the runs' places against the pursuit, compose the runs at the
pursuit's beamline over its scopes, and decide the proposal's adoption.
What differs is the one event each writes on the pursuit, so each caller
decides that and appends it beside what this returns, in one append.

## Where the bound comes from

The pursuit, and nowhere else. The beamline and the scopes were stated when
the pursuit was started, so they are read off it here, and the bound handed
to the composing seam is the pursuit's devices with `drives_no_device`
passed as `False`: a pursuit cannot claim that a run drives nothing, though
an operation declared to drive none composes with no scopes whatever the
pursuit's are.

## Refused before anything is composed

The places come first, because they need nothing loaded beyond the
operations, and a plan naming a place nobody authorized has nothing to
compose. The refusal is the caller's own error, built from the reason
`unauthorized_place` hands back, because a refused round and a refused
adoption are different refusals to whoever is driving.

## Why Counsel's adoption is not a third caller

It states its bound rather than reading one, and that is not the whole
reason. The part all three share is the proposal's own arm, decided by
Counsel's decider, and a module in Counsel that called that decider would
import the slice holding it, whose package imports the handler that would
import this module back. Counsel's adopting handler therefore keeps its
own sequence, and the sequence it shares with this one is the composing
seam in Execution, which is where the knowledge of how a run is composed
lives.

Nothing is appended here. The appends come back undone so that the caller
commits them with its own, which is what keeps the four writes one.
"""

from collections.abc import Callable
from datetime import datetime
from typing import Any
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
from keeper.infrastructure.ports.event_store import NewEvent, StreamAppend
from keeper.pursuit.aggregates.pursuit import Pursuit
from keeper.pursuit.placing import unauthorized_place


async def adopt_under(
    deps: Kernel,
    pursuit: Pursuit,
    proposal_id: UUID,
    *,
    refuse: Callable[[str], Exception],
    now: datetime,
    envelope: Callable[[str, dict[str, Any], datetime], NewEvent],
) -> tuple[UUID, list[StreamAppend]]:
    """The execution composed for the proposal, and the appends that create it and adopt it.

    Each run's operation is loaded once, and a proposal or an operation that
    is gone is refused before anything is decided. `refuse` builds the
    caller's error from the reason a run's places are not authorized.
    Every other refusal, a retired operation, a setup the beamline does not
    hold, a device use that refuses the bound, a proposal no longer open,
    is raised by the context that owns it.
    """
    proposal, proposal_version = await load_proposal_with_version(deps.event_store, proposal_id)
    if proposal is None:
        raise ProposalNotFoundError(proposal_id)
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
        raise refuse(refusal)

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
            proposal_id=proposal_id,
            beamline=beamline,
            scopes=pursuit.scopes,
            drives_no_device=False,
        ),
        execution_id=composed.execution_id,
        step_id=composed.step_ids[0],
        now=now,
    )
    return composed.execution_id, [
        *composed.appends,
        StreamAppend(
            stream_type=PROPOSAL_STREAM_TYPE,
            stream_id=proposal_id,
            expected_version=proposal_version,
            events=[
                envelope(type(event).__name__, proposal_payload(event), event.occurred_at)
                for event in adoption
            ],
        ),
    ]


__all__ = ["adopt_under"]
