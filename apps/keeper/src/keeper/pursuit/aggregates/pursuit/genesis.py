"""The events that bring a pursuit into being, whichever command asked for it.

Two commands start a pursuit, a principal on its own authority and a relay
on a person's word, and what they write first is the same: the genesis, and
the places beside it when the pursuit names any. Built here once so the
two cannot disagree about what a pursuit is, which they would the first
time somebody changed one and not the other.
"""

from datetime import datetime
from uuid import UUID

from keeper.pursuit.aggregates.pursuit.events import PursuitPlacesAuthorized, PursuitStarted
from keeper.pursuit.aggregates.pursuit.state import (
    Budget,
    PursuitBeamline,
    PursuitGoal,
    validate_places,
    validate_scopes,
)


def genesis(
    *,
    pursuit_id: UUID,
    actor_id: UUID,
    goal: PursuitGoal,
    beamline: PursuitBeamline,
    scopes: tuple[str, ...],
    budget: Budget,
    places: tuple[str, ...],
    compute_places: tuple[str, ...],
    occurred_at: datetime,
) -> list[PursuitStarted | PursuitPlacesAuthorized]:
    """The genesis always, and the places beside it only when the pursuit names some.

    A pursuit naming none is written exactly as every pursuit was before
    places could be named, and reads the same way: it authorizes no place.
    Raises `InvalidPursuitScopesError` and `InvalidPursuitPlacesError` on
    what the value objects could not check alone.
    """
    checked_places = validate_places(places, kind="places")
    checked_compute = validate_places(compute_places, kind="compute places")
    events: list[PursuitStarted | PursuitPlacesAuthorized] = [
        PursuitStarted(
            pursuit_id=pursuit_id,
            actor_id=actor_id,
            goal=goal.value,
            beamline=beamline.value,
            scopes=validate_scopes(scopes),
            budget={dimension.value: limit for dimension, limit in budget.limits.items()},
            occurred_at=occurred_at,
        )
    ]
    if checked_places or checked_compute:
        events.append(
            PursuitPlacesAuthorized(
                pursuit_id=pursuit_id,
                places=checked_places,
                compute_places=checked_compute,
                occurred_at=occurred_at,
            )
        )
    return events


__all__ = ["genesis"]
