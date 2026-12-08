"""The loop a question was asked for: what it allows, and what it has done.

A pursuit is a person's standing authorization for a machine to keep
working toward a goal at one beamline: which devices it may drive, which
places it may read, write and move data at, where it may process, and how
much it may spend. Each round of it puts one question about the execution
the round before dispatched, and a thinker answers that question.

A case alone cannot say any of this. It is one execution, and an execution
records what happened and never what else was allowed to happen. A thinker
choosing the next step from the case alone chooses blind: it cannot tell
that a second compute place was granted when the first was down, or that
the same step has already failed three times in three rounds.

## Why the earlier rounds come with their cases

What a pursuit has tried is the executions its rounds observed, and the
record of each is a case like the one in hand. So every round other than
the one that put this question carries the case of the execution it was
about, assembled the same way and by the same join. A rule counting how
often a place has failed reads those cases, and nothing here counts for it.

The round that put this question carries none. Its execution is the case
being answered, and carrying it twice would give a reader two copies of
one execution that a later edit could make disagree.

## Why the words are the record's

`status`, a round's `outcome` and the budget's dimensions are passed
through as the keeper spells them, for the reason a step's outcome is: a
type here that renamed them would be deciding what they mean before
anything had read them, and a new word over there would be dropped here
rather than shown.

## What this does not carry

Who authorized it, when, and why a held pursuit is held. A thinker is
only ever asked a question by a pursuit that is running, so the last is
never set when one is read here, and the first two say nothing about what
to do next. A reader who wants them reads the pursuit.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from thinker.case import Case


@dataclass(frozen=True, slots=True)
class Round:
    """One turn of the loop, as the record holds it.

    `outcome` is None while the round is open, and the round that put the
    question being answered is always open. `dispatched_id` is the
    execution an advancing round sent out, which the next round observes,
    and None on every other.

    `observed` is the case of the execution the round was about, and None
    on the round that put the question being answered, whose case is the
    one in hand.
    """

    index: int
    execution_id: str
    inquiry_id: str
    outcome: str | None
    dispatched_id: str | None
    observed: Case | None = None


@dataclass(frozen=True, slots=True)
class Pursuit:
    """A standing authorization, and every round it has opened.

    `scopes`, `places` and `compute_places` are what its runs may touch, in
    the record's order. An empty one authorizes none: the keeper refuses a
    placed run inside a pursuit naming no places, so an empty list is a
    refusal waiting to happen and not an absence of opinion.

    `budget` holds the limit of each dimension the pursuit was given, and
    `spent` what it has used of every dimension, so a dimension in `spent`
    and not in `budget` is one it may use without limit.

    `rounds` is in the order they opened, the question's own round last.
    """

    pursuit_id: str
    goal: str
    beamline: str
    status: str
    scopes: tuple[str, ...]
    places: tuple[str, ...]
    compute_places: tuple[str, ...]
    budget: Mapping[str, int]
    spent: Mapping[str, int]
    rounds: tuple[Round, ...]

    def earlier(self) -> tuple[Round, ...]:
        """The rounds that have closed, which are every round before the question's own.

        A pursuit opens one round at a time and a thinker is asked only by
        an open one, so closed is the same as earlier. Read off the outcome
        rather than off which rounds carry a case, so the answer does not
        depend on whether the cases have been read yet.
        """
        return tuple(turn for turn in self.rounds if turn.outcome is not None)


__all__ = ["Pursuit", "Round"]
