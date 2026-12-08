"""The kinds of failure a conductor names, and the word for each.

A conductor reports a broken step's cause as the class of the error that
broke it, and three of those classes name a kind: what can be done next,
rather than what any service called its fault. Those three classes are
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

if TYPE_CHECKING:
    from collections.abc import Mapping

    from thinker.case import Step

PLACE_UNAVAILABLE: Final = "place-unavailable"
"""The place a step reached for could not take the work, so another may."""

INPUT_UNUSABLE: Final = "input-unusable"
"""What a step was handed could not be used, so what made it has to run again."""

ACCESS_REFUSED: Final = "access-refused"
"""The place refused this account, which only a person can change."""

KINDS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "PlaceUnavailableError": PLACE_UNAVAILABLE,
        "InputUnusableError": INPUT_UNUSABLE,
        "AccessRefusedError": ACCESS_REFUSED,
    }
)
"""Each class a conductor raises for a kind, and the word for that kind."""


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


__all__ = ["ACCESS_REFUSED", "INPUT_UNUSABLE", "KINDS", "PLACE_UNAVAILABLE", "kind_of"]
