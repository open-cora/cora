"""Whether a proposal's runs stay inside the places a pursuit authorizes.

Two callers, and they are why this is here rather than in either of them.
Closing a round on a proposal and adopting a proposal under a pursuit both
compose runs on the pursuit's authority, so both check the runs' places
against it before anything is composed, and one slice may not import
another. Each raises its own error with the reason this hands back, because
a refused round and a refused adoption are different refusals to whoever
is driving.

Not in the aggregate, because the rule reads Execution's operations and the
aggregate reaches no sibling. The feature layer is where this context's
edges onto Execution are, and this sits beside the slices that take them.

## Who says which values are places

The pursuit says which places, and the facility says which values. A
pursuit names the places its runs may read, write and move data between
and the compute places they may process at, and each operation declares
which of a run's parameters name one of each. Every run's places are read
through its operation's declaration and checked against the pursuit's, and
the first that is not authorized is the one reported, naming the run, the
parameter and the place.

Nothing is inferred on either side. A run of an operation whose place use
nobody has declared is refused rather than read as naming nothing, because
a move nobody can read the ends of is a move that could go anywhere a
conductor routes. A pursuit that named no places authorizes none, so its
work may only drive devices.

A retired operation is left to the composing seam, which refuses it first
whatever else is true of it. Its place use can no longer be declared, so a
refusal about that would send the caller after a fix that cannot be made.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from keeper.execution.aggregates.operation import Operation
from keeper.pursuit.aggregates.pursuit import Pursuit


def unauthorized_place(
    pursuit: Pursuit,
    runs: Sequence[tuple[Operation, Mapping[str, Any]]],
) -> str | None:
    """Why the first run outside the pursuit's places is refused, or None if none is.

    Pure. Runs are checked in the order proposed and the first refusal is
    the one returned, so the same plan meets the same refusal on every
    attempt. Runs are named by their place in the proposal, counted from
    zero. A parameter a run leaves out names nothing, so a collection that
    does not say where it lands is checked for its devices alone.
    """
    for index, (operation, parameters) in enumerate(runs):
        if operation.is_retired:
            continue
        declared = operation.place_use
        if declared is None:
            return (
                f"run {index} is of operation {operation.id}, and nothing has declared "
                "which of its parameters name places, so this pursuit cannot tell which "
                "places the run would use"
            )
        for parameter, place in declared.places_in(parameters):
            if place not in pursuit.places:
                return (
                    f"run {index} names {place!r} in {parameter!r}, and this pursuit does "
                    "not authorize that place"
                )
        for parameter, place in declared.compute_places_in(parameters):
            if place not in pursuit.compute_places:
                return (
                    f"run {index} processes at {place!r}, named in {parameter!r}, and this "
                    "pursuit does not authorize that compute place"
                )
    return None


__all__ = ["unauthorized_place"]
