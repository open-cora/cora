"""Turning a pursuit: the port a driver needs, and what one pass does.

A pursuit is a standing authorization that advances a round at a time. It
observes an execution, puts a question about it, and when the answer comes
back it acts on it and dispatches whatever that answer proposed. The record
holds all of that. Nothing in the record drives it, deliberately: something
outside notices that an execution ended and calls in, the way the work
intake notices that one was dispatched.

This is that something, split the way everything else here is split. The
Protocol says what a driver needs of the record; `turn_once` says what one
pass does with it; neither knows how either reaches the other.

## What a round observes

The execution the round before it dispatched, and nothing else. A pursuit
observes the work it caused, so a pass waits for that one execution to end
and asks about it, and never looks at what else has ended at the beamline.

Anything wider forks the loop. A driver that asked about every execution
ending at the beamline would put a question about a person's scan, or
about another pursuit's work, and an answer proposing something there
starts a second line of work inside one pursuit that never rejoins the
first. Both then spend one budget. A pursuit started at a beamline with a
past would also begin on that past, oldest first, and reach its own work
only after it.

What a pursuit observes first is not a driver's to choose. Its first
round, and the first after it is resumed, are left to whoever started or
resumed it, who names the execution to go on from. That choice decides what
the first answer is about, which makes it a person's call in the way the
goal and the scopes are, and a driver that made it would be choosing what
an authorization acts on. So a pursuit nobody has opened a round for is
left alone, and dispatches nothing.

## Why a pass carries no state

The thing driving a pursuit has to survive being restarted and being
duplicated. That is not a nicety: the record refuses a second round about
one execution, which is what makes a crashed driver safe to bring back,
and the guarantee is worth nothing if the driver has to remember where it
got to in order to use it.

So a pass reads a pursuit and decides from what it reads. An open round is
one whose outcome is not set, which the record now says out loud. The
execution to wait for is the one its latest round dispatched, which the
same read names. Both come off one read, so two drivers looking at one
pursuit reach the same conclusion, and the loser of any race is refused by
the record rather than by anything arranged here.

## Why it closes before it opens

A pursuit asks one question at a time. A pass that opened a second round
while the first was unanswered would have two questions outstanding about
one goal, and the budget counts rounds, so it would also spend twice as
fast as the loop it was authorizing. Closing first is what keeps the loop
sequential without anything having to hold a lock.

## Why a spent pursuit is reported and not asked about

Running out of a budget dimension stops nothing. It is a fact about a
counter and the clock rather than something anybody did, so the record
writes no event and no status for it, and the pursuit stays running with no
round able to open until somebody withdraws it. Asking anyway is refused on
every pass with the same conflict a driver sees when it loses a race, so the
two would read alike in a log while one moves on by itself and the other
never will. The record's read of a pursuit names the dimension that ran
out, so a pass that finds one asks nothing and says which.

It closes first all the same. A round answered before the budget ran out is
the record's to act on, and closing one is not refused for a spent budget.

## What it does not decide

Whether to go on. Only the record knows that: closing a round on an
advancing answer leaves the pursuit running and dispatches work, and every
other answer stops it or holds it. A pass reports what the close came to
and asks again next time, which is why nothing here reads a status beyond
the listing that produced the pursuit. The one thing it reads about a
budget is the record's own word that a dimension has run out, and that
decides nothing the record has not already decided.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Sequence


@dataclass(frozen=True, slots=True)
class Round:
    """One turn of a pursuit's loop, as a driver reads it.

    `outcome` is unset while the round is waiting on an answer, and that
    is the whole of how a driver tells where the loop is. A count of
    rounds cannot tell a question still outstanding from one already
    acted on, because both leave the pursuit running.

    `dispatched_id` is the work an advancing answer became, and unset on
    every other round. It is what the next round observes once it has
    ended, which is why a driver reads it at all.
    """

    index: int
    execution_id: str
    inquiry_id: str
    outcome: str | None = None
    dispatched_id: str | None = None

    @property
    def is_open(self) -> bool:
        """Whether this round is still waiting on an answer."""
        return self.outcome is None


@dataclass(frozen=True, slots=True)
class Pursuit:
    """One authorization, as much of it as a driver needs: its rounds and whether it ran out.

    Not the goal, the scopes, the budget or the beamline. A driver states
    none of them and may not: they are read off the record when a round
    closes, by the handler that applies them. Carrying them here would be
    a copy of a permission, which is the one thing this process must not
    hold. Not even the beamline is needed to find the next thing to ask
    about, because that is the execution the pursuit itself dispatched.

    `exhausted_by` is not the budget. It is the record's own name for the
    first dimension with nothing left, read off the same response as the
    rounds, and unset while every bounded one has room. A driver uses it
    for one thing, which is not to ask.
    """

    pursuit_id: str
    rounds: tuple[Round, ...] = ()
    exhausted_by: str | None = None


@dataclass(frozen=True, slots=True)
class Closed:
    """What closing a round came to, as the record reports it."""

    outcome: str
    dispatched_id: str | None = None


@runtime_checkable
class Turning(Protocol):
    """Reading pursuits and moving them on, over whatever reaches the record."""

    def pursuits(self) -> Sequence[Pursuit]:
        """Every pursuit still authorized to advance, with its rounds."""
        ...

    def ended(self, execution_id: str) -> bool:
        """Whether this execution has finished.

        One execution rather than a listing, because a pass waits on
        exactly one: the one its pursuit's latest round dispatched.

        Parked is not finished. A walk that stopped at a step still running
        somewhere else is coming back to finish, and a question put then
        would be about half of what was dispatched.
        """
        ...

    def answered(self, inquiry_id: str) -> bool:
        """Whether a thinker has concluded on this inquiry yet."""
        ...

    def open_round(self, pursuit_id: str, execution_id: str) -> str | None:
        """Ask about one execution, and say which inquiry carries the question.

        `None` where the record refused the round, whichever reason it gave:
        this pursuit has already asked about that execution, or it has
        stopped, been held or spent a budget. The first is the retry
        guard working rather than a fault, and it is what a second driver
        sees when it loses a race it did not know it was in. `None` does
        not say which it was.
        """
        ...

    def close_round(self, pursuit_id: str, index: int) -> Closed:
        """Read the answer, act on it, and end the round."""
        ...


@dataclass(frozen=True, slots=True)
class Opened:
    """A question was put about the work the latest round dispatched."""

    pursuit_id: str
    execution_id: str
    inquiry_id: str


@dataclass(frozen=True, slots=True)
class Settled:
    """An answer came back and the record acted on it."""

    pursuit_id: str
    index: int
    outcome: str
    dispatched_id: str | None = None


@dataclass(frozen=True, slots=True)
class Waited:
    """A question is outstanding and no thinker has answered it yet."""

    pursuit_id: str
    inquiry_id: str


@dataclass(frozen=True, slots=True)
class Watched:
    """The work the latest round dispatched has not ended, so there is nothing to ask yet."""

    pursuit_id: str
    execution_id: str


@dataclass(frozen=True, slots=True)
class Idled:
    """Nothing to ask about until somebody opens a round.

    The pursuit has no round yet, or its latest round did not advance,
    which on a running pursuit means it was held and has been resumed.
    Either way it has no work of its own to observe, and what it observes
    next is named by whoever opens its next round.
    """

    pursuit_id: str


@dataclass(frozen=True, slots=True)
class Spent:
    """A budget dimension has run out, so nothing is asked and nothing will be.

    `dimension` is the record's name for it. The pursuit is still running,
    and stays so until somebody withdraws it: no round can open on it, a
    person's included.
    """

    pursuit_id: str
    dimension: str


@dataclass(frozen=True, slots=True)
class Rejected:
    """The record would not open a round about the work this pursuit dispatched.

    Another driver may have asked first, and then the next pass finds that
    round open. The pursuit may have stopped or been held since it was
    read, or a budget may have run out in between, which the next pass
    reports as spent.
    """

    pursuit_id: str
    execution_id: str


Turn = Opened | Settled | Waited | Watched | Idled | Spent | Rejected
"""What one pass over one pursuit did.

Seven outcomes and not a boolean, because a caller logging this wants to
tell a loop that is waiting from one that cannot go on without somebody.
Waited and Watched move again on their own, once a thinker answers or the
dispatched work ends. Idled does not: nothing moves it until a person
opens a round. Spent never moves again, and only withdrawing it ends it.
"""


def turn_once(turning: Turning, pursuit: Pursuit) -> Turn:
    """Move one pursuit on by at most one step.

    Closes an outstanding round when its answer has landed. Otherwise,
    unless a budget has run out, asks about the execution the latest round
    dispatched, once that has ended, and about nothing else. Does nothing
    else, and in particular does not
    loop: a caller that wants the pursuit driven to a standstill calls
    again, which is also what a caller that crashed does when it comes
    back.

    The latest round is the one with the highest index rather than the
    last in the list. The number is a fact the record states, and a
    position is only a fact about how one read happened to arrive.
    """
    waiting = next((turn for turn in pursuit.rounds if turn.is_open), None)
    if waiting is not None:
        if not turning.answered(waiting.inquiry_id):
            return Waited(pursuit_id=pursuit.pursuit_id, inquiry_id=waiting.inquiry_id)
        closed = turning.close_round(pursuit.pursuit_id, waiting.index)
        return Settled(
            pursuit_id=pursuit.pursuit_id,
            index=waiting.index,
            outcome=closed.outcome,
            dispatched_id=closed.dispatched_id,
        )

    if pursuit.exhausted_by is not None:
        return Spent(pursuit_id=pursuit.pursuit_id, dimension=pursuit.exhausted_by)

    latest = max(pursuit.rounds, key=lambda turn: turn.index, default=None)
    if latest is None or latest.dispatched_id is None:
        return Idled(pursuit_id=pursuit.pursuit_id)
    dispatched = latest.dispatched_id
    if not turning.ended(dispatched):
        return Watched(pursuit_id=pursuit.pursuit_id, execution_id=dispatched)
    inquiry_id = turning.open_round(pursuit.pursuit_id, dispatched)
    if inquiry_id is None:
        return Rejected(pursuit_id=pursuit.pursuit_id, execution_id=dispatched)
    return Opened(
        pursuit_id=pursuit.pursuit_id,
        execution_id=dispatched,
        inquiry_id=inquiry_id,
    )


__all__ = [
    "Closed",
    "Idled",
    "Opened",
    "Pursuit",
    "Rejected",
    "Round",
    "Settled",
    "Spent",
    "Turn",
    "Turning",
    "Waited",
    "Watched",
    "turn_once",
]
