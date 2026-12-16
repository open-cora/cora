"""Replay Pursuit events to reconstruct current state.

`evolve` applies one event. `fold` walks a whole stream from the empty
state, which is what the read path calls after loading rows.

Both are pure and total: the same events in the same order always give the
same state, on any machine, years apart. That is the property the whole
approach rests on, and it is why nothing here reads a clock, a config value
or a database.

The wildcard arm calls `assert_never`, so adding an event class to the union
without handling it here is a type error rather than a state that silently
comes back as None.
"""

from collections.abc import Sequence
from dataclasses import replace
from typing import assert_never

from keeper.infrastructure.slices.evolver import require_state
from keeper.pursuit.aggregates.pursuit.events import (
    PursuitCharged,
    PursuitEvent,
    PursuitPlacesAuthorized,
    PursuitProposalAdopted,
    PursuitRelayed,
    PursuitResumed,
    PursuitRoundClosed,
    PursuitRoundOpened,
    PursuitStarted,
    PursuitWithdrawn,
)
from keeper.pursuit.aggregates.pursuit.state import (
    Approver,
    Budget,
    BudgetDimension,
    InvalidPursuitChargeError,
    Pursuit,
    PursuitAdoption,
    PursuitBeamline,
    PursuitGoal,
    PursuitRound,
    PursuitStatus,
    RoundOutcome,
    validate_places,
    validate_scopes,
)


def evolve(state: Pursuit | None, event: PursuitEvent) -> Pursuit:
    """Apply one event to the state before it.

    The genesis arm builds the pursuit and ignores the prior state, which
    must be None. The other three require one: nothing can be withdrawn,
    charged or asked about that was never authorized.

    Charges accumulate rather than replace, so a reporter sending what one
    round spent does not have to know what every round before it spent. The
    arm adds to whatever is there, which is also what makes a redelivered
    charge wrong rather than harmless, and is why the surface that writes
    one is the one place in this context that carries a retry key.

    A charge against a dimension this record computes for itself is refused
    here as well as at the decider. Both checks are the same rule and
    neither is redundant: the decider stops one arriving, and this stops
    one already stored from being counted twice, which is the direction
    that would quietly give a loop more room than it was authorized.

    The round index rides the event rather than being taken from the length
    of what is folded so far. A fold that numbered rounds itself would
    renumber them if one were ever removed, and the number is what a later
    call uses to name the round it is closing.

    Closing a round is the one arm that sets the status from data rather
    than from which arm ran, and `_after` is the whole of that mapping. The
    outcome is still reconstructed as the closed type first, so a value
    that is no longer one of the four fails here rather than reaching a
    reader as a string nothing checked. The same arm notes which round put
    the pursuit on hold, and resuming and withdrawing clear it, because the
    rounds alone cannot say which one answered last.

    Every closed type is reconstructed rather than carried across as the
    primitives the payload holds. That is what re-validates them on read: a
    goal that has outgrown its bound, a beamline that has, a scope list
    or a place list that has, and a budget naming a dimension that is no
    longer one of the seven all fail here, at the fold, rather than reaching
    a caller as strings nothing checked.

    The places arm sets both lists at once. Only the start writes it, in
    the append that writes the genesis, so a stream carrying it anywhere
    else is one nothing here could have written, and the fold does not
    defend against that any more than the operation's fold defends against
    a second declaration.

    `started_at` comes off the genesis event rather than off the envelope.
    Both hold the same moment, because the command that produces this event
    accepts no timestamp from its caller, and the one the fold can see is
    the payload's.

    An adoption appends and moves nothing else. It leaves the status where
    it was, because only a pursuit already running can adopt, and adopting
    is not an answer that could hold or stop it.

    The status is set by which arm ran and is never read off a payload, so
    it cannot contradict the event that produced it.
    """
    match event:
        case PursuitStarted(
            pursuit_id=pursuit_id,
            actor_id=actor_id,
            goal=goal,
            beamline=beamline,
            scopes=scopes,
            budget=budget,
            occurred_at=occurred_at,
        ):
            _ = state
            return Pursuit(
                id=pursuit_id,
                actor_id=actor_id,
                goal=PursuitGoal(goal),
                beamline=PursuitBeamline(beamline),
                scopes=validate_scopes(scopes),
                budget=Budget({BudgetDimension(name): limit for name, limit in budget.items()}),
                started_at=occurred_at,
                status=PursuitStatus.RUNNING,
            )
        case PursuitPlacesAuthorized(places=places, compute_places=compute_places):
            return replace(
                require_state(state, "PursuitPlacesAuthorized"),
                places=validate_places(places, kind="places"),
                compute_places=validate_places(compute_places, kind="compute places"),
            )
        case PursuitRelayed(issuer=issuer, subject=subject):
            return replace(
                require_state(state, "PursuitRelayed"),
                approver=Approver(issuer=issuer, subject=subject),
            )
        case PursuitRoundOpened(
            round_index=round_index, execution_id=execution_id, inquiry_id=inquiry_id
        ):
            opening = require_state(state, "PursuitRoundOpened")
            return replace(
                opening,
                rounds=(
                    *opening.rounds,
                    PursuitRound(
                        index=round_index,
                        execution_id=execution_id,
                        inquiry_id=inquiry_id,
                    ),
                ),
            )
        case PursuitRoundClosed(
            round_index=round_index,
            outcome=outcome,
            proposal_id=proposal_id,
            dispatched_id=dispatched_id,
        ):
            closing = require_state(state, "PursuitRoundClosed")
            ended = RoundOutcome(outcome)
            after = _after(ended)
            return replace(
                closing,
                rounds=tuple(
                    replace(
                        turn,
                        outcome=ended,
                        proposal_id=proposal_id,
                        dispatched_id=dispatched_id,
                    )
                    if turn.index == round_index
                    else turn
                    for turn in closing.rounds
                ),
                status=after,
                holding_index=round_index if after is PursuitStatus.HELD else None,
            )
        case PursuitProposalAdopted(proposal_id=proposal_id, dispatched_id=dispatched_id):
            adopting = require_state(state, "PursuitProposalAdopted")
            return replace(
                adopting,
                adoptions=(
                    *adopting.adoptions,
                    PursuitAdoption(proposal_id=proposal_id, dispatched_id=dispatched_id),
                ),
            )
        case PursuitResumed():
            return replace(
                require_state(state, "PursuitResumed"),
                status=PursuitStatus.RUNNING,
                holding_index=None,
            )
        case PursuitCharged(dimension=dimension, amount=amount):
            charged = require_state(state, "PursuitCharged")
            spent = BudgetDimension(dimension)
            if not spent.is_reported:
                raise InvalidPursuitChargeError(
                    charged.id, f"{spent} is counted from this record and cannot be charged"
                )
            return replace(
                charged,
                charged={**charged.charged, spent: charged.charged.get(spent, 0) + amount},
            )
        case PursuitWithdrawn(actor_id=actor_id):
            return replace(
                require_state(state, "PursuitWithdrawn"),
                status=PursuitStatus.STOPPED,
                stopped_by=actor_id,
                holding_index=None,
            )
        case _:
            assert_never(event)


def _after(outcome: RoundOutcome) -> PursuitStatus:
    """The status a pursuit is in once a round closes this way.

    Three of the four leave the loop unable to turn again on its own, and
    the difference between them is whether a person can put it back. Only
    the advancing outcome leaves it running, which is the whole of the
    control flow written as one function.
    """
    if outcome is RoundOutcome.ADVANCED:
        return PursuitStatus.RUNNING
    if outcome.holds:
        return PursuitStatus.HELD
    return PursuitStatus.STOPPED


def fold(events: Sequence[PursuitEvent]) -> Pursuit | None:
    """Replay a stream from the empty state. None means no events at all.

    Takes a `Sequence` rather than a `list` so a caller holding a list of
    one concrete event type can pass it without a cast, which is most
    callers in tests.
    """
    state: Pursuit | None = None
    for event in events:
        state = evolve(state, event)
    return state


__all__ = ["evolve", "fold"]
