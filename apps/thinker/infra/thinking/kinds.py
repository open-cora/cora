"""The kinds of failure a conductor names, and the word for each.

A conductor reports a broken step's cause as the class of the error that
broke it, and four of those classes name a kind: what can be done next,
rather than what any service called its fault. Those four classes are
the conductor's, and this package cannot import them: the two ship as
separate repositories. So their names are spelled here, and a check in the
development tree that holds both compares this table with the one the
conductor declares, because nothing else reads both.

The words are the conductor's own words for the kinds, which are also
words the keeper accepts as an answer's grounds.

## Why a cause is read up to its first colon

The keeper takes only a class name as a cause now. A step that broke
before it did may carry the class name followed by its message, and that
step is still on the record, so a cause is read up to its first colon and
the rest is passed over.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from outcomes import faulted

if TYPE_CHECKING:
    from collections.abc import Mapping

    from thinker.case import Case, Step

PLACE_UNAVAILABLE: Final = "place-unavailable"
"""The place a step reached for could not take the work, so another may."""

INPUT_UNUSABLE: Final = "input-unusable"
"""What a step was handed could not be used, so what made it has to run again."""

ACCESS_REFUSED: Final = "access-refused"
"""The place refused this account, which only a person can change."""

BEAM_LOST: Final = "beam-lost"
"""The beam was not there for all of a scan, so the same scan is taken again."""

KINDS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "PlaceUnavailableError": PLACE_UNAVAILABLE,
        "InputUnusableError": INPUT_UNUSABLE,
        "AccessRefusedError": ACCESS_REFUSED,
        "BeamLostError": BEAM_LOST,
    }
)
"""Each class a conductor raises for a kind, and the word for that kind."""

TRIES: Final = 2
"""How many times one pursuit tries again after one kind of failure.

The third failure of a kind refers the pursuit to a person with what each
execution failed as, rather than spending more beam time or compute on a
cause the earlier tries have not cured. Every profile that reads kinds
counts by this one number, so two of them cannot come to give a pursuit
different numbers of tries.
"""

OUT_OF_TRIES: Final = "out-of-tries"
"""The grounds an answer gives when that limit is what stopped it."""


def kind_of(step: Step) -> str | None:
    """The kind a broken step's cause names, or None for a cause that names none.

    None as well for a step with no cause, which is every step that did not
    break and every step whose engine, rather than its driver, reported the
    fault: an engine says it failed and never what kind of failure it was.
    """
    became = step.became
    if became is None or became.cause is None:
        return None
    return KINDS.get(became.cause.split(":", 1)[0].strip())


def observed(case: Case) -> list[Case]:
    """Every execution the case's pursuit has observed, earliest first, this one last."""
    pursuit = case.pursuit
    earlier = [] if pursuit is None else [turn.observed for turn in pursuit.earlier()]
    return [*(seen for seen in earlier if seen is not None), case]


def first_failure(seen: Case) -> Step | None:
    """The step an execution's walk stopped on, if it stopped on one.

    Only the first, because the walk stops at the first failure, and
    anything broken after it was reported by an engine, which names no kind.
    """
    return next((step for step in seen.steps if faulted(step)), None)


def tries(case: Case, kind: str) -> int:
    """How many executions in this pursuit, this one included, failed first as this kind."""
    return sum(
        1
        for seen in observed(case)
        if (failed := first_failure(seen)) is not None and kind_of(failed) == kind
    )


__all__ = [
    "ACCESS_REFUSED",
    "BEAM_LOST",
    "INPUT_UNUSABLE",
    "KINDS",
    "OUT_OF_TRIES",
    "PLACE_UNAVAILABLE",
    "TRIES",
    "first_failure",
    "kind_of",
    "observed",
    "tries",
]
