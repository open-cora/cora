"""The decision: whether this pursuit may authorize the work, and what it records.

Update-style on the pursuit's stream. The proposal's arm is Counsel's
decider and the procedure and execution are Execution's, both called by
the handler, so this function's whole job is the arm that belongs to the
pursuit: refusing what it does not authorize, and recording what it did.

Pure. No awaits, no ports, no clock.

The places a proposal's runs name are not checked here, for the reason a
round's close does not check them in its decider either: reading them
means loading each run's operation, which is Execution's record, and
`adopt_under` asks `unauthorized_place` before anything is composed. What this
decides is about the pursuit alone.
"""

from datetime import datetime
from uuid import UUID

from keeper.pursuit.aggregates.pursuit import (
    Pursuit,
    PursuitProposalAdopted,
    PursuitProposalCannotBeAdoptedError,
)
from keeper.pursuit.features.adopt_pursuit_proposal.command import AdoptPursuitProposal


def decide(
    state: Pursuit,
    command: AdoptPursuitProposal,
    *,
    dispatched_id: UUID,
    now: datetime,
) -> list[PursuitProposalAdopted]:
    """Decide the event produced by adopting a proposal under a pursuit.

    Invariants:
      - The pursuit must be running -> PursuitProposalCannotBeAdoptedError
      - No bounded budget dimension may have run out
        -> PursuitProposalCannotBeAdoptedError

    Running, the same reading that refuses closing a round: a held pursuit
    waits for a person and a stopped one is finished, so neither authorizes
    anything, however the work arrives.

    The budget is checked here because nothing else would check it. Opening
    a round is where a budget refuses a loop, and adopting under a pursuit
    opens no round, so without this an exhausted pursuit would still start
    work. Any bounded dimension counts, not only executions: a budget is
    whichever runs out first. What this adds is one execution and no round,
    which the fold counts.

    `dispatched_id` is not the caller's. It was minted by the composing
    seam moments earlier, for an execution this same transaction creates.
    """
    if not state.is_running:
        raise PursuitProposalCannotBeAdoptedError(
            command.pursuit_id, command.proposal_id, f"the pursuit is {state.status}"
        )
    exhausted = state.exhausted_by(now=now)
    if exhausted is not None:
        raise PursuitProposalCannotBeAdoptedError(
            command.pursuit_id,
            command.proposal_id,
            f"the pursuit has spent its budget of {exhausted}",
        )
    return [
        PursuitProposalAdopted(
            pursuit_id=command.pursuit_id,
            proposal_id=command.proposal_id,
            dispatched_id=dispatched_id,
            occurred_at=now,
        )
    ]


__all__ = ["decide"]
