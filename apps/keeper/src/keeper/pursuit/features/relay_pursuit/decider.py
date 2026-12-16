"""The decision: what relaying a pursuit produces.

Pure. The ceiling arrives as a parameter, read from the deployment's
settings when the context was wired, so this function has nothing to fetch.

The genesis and the places are what starting the same pursuit would write,
built by the aggregate's own `genesis` that starting uses too, so the two
commands cannot disagree about what a pursuit is. What this adds is the ceiling, checked
first, and the approver, written last in the same append.
"""

from collections.abc import Mapping
from datetime import datetime
from uuid import UUID

from keeper.pursuit.aggregates.pursuit import (
    BudgetDimension,
    Pursuit,
    PursuitAlreadyExistsError,
    PursuitExceedsCeilingError,
    PursuitPlacesAuthorized,
    PursuitRelayed,
    PursuitStarted,
    genesis,
)
from keeper.pursuit.features.relay_pursuit.command import RelayPursuit


def decide(
    state: Pursuit | None,
    command: RelayPursuit,
    *,
    actor_id: UUID,
    now: datetime,
    new_id: UUID,
    ceiling: Mapping[BudgetDimension, int],
) -> list[PursuitStarted | PursuitPlacesAuthorized | PursuitRelayed]:
    """Decide the events produced by relaying a pursuit.

    Invariants, beyond every one starting a pursuit holds:
      - State must be None -> PursuitAlreadyExistsError
      - The deployment must set a ceiling -> PursuitExceedsCeilingError
      - The budget must bound every dimension the ceiling names, each at
        or under it -> PursuitExceedsCeilingError

    A dimension the budget names and the ceiling does not is left to the
    budget. The ceiling is what a deployment chose to cap; a pursuit that
    bounds itself further on another axis is narrower, never wider.
    """
    if state is not None:
        raise PursuitAlreadyExistsError(state.id)
    why = _beyond(command, ceiling)
    if why:
        raise PursuitExceedsCeilingError(why)
    started = genesis(
        pursuit_id=new_id,
        actor_id=actor_id,
        goal=command.goal,
        beamline=command.beamline,
        scopes=command.scopes,
        budget=command.budget,
        places=command.places,
        compute_places=command.compute_places,
        occurred_at=now,
    )
    return [
        *started,
        PursuitRelayed(
            pursuit_id=new_id,
            issuer=command.approver.issuer,
            subject=command.approver.subject,
            occurred_at=now,
        ),
    ]


def _beyond(command: RelayPursuit, ceiling: Mapping[BudgetDimension, int]) -> str:
    """How the budget goes past the ceiling, or nothing when it stays inside."""
    if not ceiling:
        return "this deployment sets no ceiling, so no pursuit may be started on a relay's word"
    limits = command.budget.limits
    for dimension in sorted(ceiling):
        most = ceiling[dimension]
        if dimension not in limits:
            return f"it leaves {dimension} unbounded, and the ceiling is {most}"
        if limits[dimension] > most:
            return f"it asks for {limits[dimension]} {dimension}, and the ceiling is {most}"
    return ""


__all__ = ["decide"]
