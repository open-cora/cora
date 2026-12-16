"""The intent: start a pursuit a person approved, on the word of the relay that heard them."""

from dataclasses import dataclass

from keeper.pursuit.aggregates.pursuit import Approver, Budget, PursuitBeamline, PursuitGoal


@dataclass(frozen=True)
class RelayPursuit:
    """Start a pursuit as `StartPursuit` does, naming the person whose yes this carries.

    Every field `StartPursuit` has, for the same reasons, and one more.
    `approver` is the person, as the relay knows them, and is required:
    a relay starting a pursuit nobody approved is a relay authorizing its
    own work, which is the one thing it exists to prevent.

    A separate command rather than an optional field on `StartPursuit`,
    because the two are granted apart. A principal holding this one holds
    it alone, so a relay cannot leave the approver out and start a pursuit
    the ceiling never sees.

    Who relayed it is not here. It is the authenticated principal, written
    by the handler as the pursuit's actor, for the reason a starter is.
    """

    goal: PursuitGoal
    beamline: PursuitBeamline
    scopes: tuple[str, ...]
    budget: Budget
    approver: Approver
    places: tuple[str, ...] = ()
    compute_places: tuple[str, ...] = ()


__all__ = ["RelayPursuit"]
