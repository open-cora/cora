"""One word per step, and the tally a walk comes back with.

Distinct classes rather than one record carrying a verdict string, which
is the move `apps/keeper` makes throughout for the same reason: a field can
be set wrong and a class cannot, and the thing reading a tally keys off
the class rather than parsing a word.

Six classes and five words. `Refused` and `Declined` both travel as
the one word the keeper has for a step that did not start, and they are
kept apart here because an operator does different things about them.
Collapsing them would be putting a deployment's question into the only
field a reader of this process has.

The vocabulary is deliberately small and none of it says whether the
science worked. `Done` means the seam returned without raising. That is not
the same as the step having done what it meant to: a scan whose data was
corrupted can still come back `success`. A word here implying otherwise would be the same
overclaim `apps/keeper` refused when it picked `reported` over `witnessed`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from conductor.claims import Scope
    from conductor.seams import Ran

EXECUTION_STEP_CAUSE_PATTERN = "^[A-Za-z_][A-Za-z0-9_]*$"
"""The keeper's shape for a broken step's cause: a bare identifier.

The keeper refuses a report whose cause is anything else, so a cause of
this shape is the only kind a walk can be sure of landing. Copied rather
than imported, because this package ships as a repository of its own and
the keeper will not be beside it. The copy is compared against the
keeper's own by a check in the tree that holds both projects, which is
the only place able to see the two at once.
"""

EXECUTION_STEP_CAUSE_MAX_LENGTH = 200
"""The keeper's bound on how long that cause may be, copied for the same reason."""

_CLASS_NAME = re.compile(EXECUTION_STEP_CAUSE_PATTERN)


@dataclass(frozen=True, slots=True)
class Done:
    """The step ran and the seam returned. Says nothing about the result."""

    step: str
    ran: Ran | None = None


@dataclass(frozen=True, slots=True)
class Refused:
    """A claim conflict stopped the step before it touched anything.

    The only outcome here that is unambiguously good news when it
    happens: nothing was touched, and the hold did what it is for.

    It does not happen under the daemon this package ships. That walks
    one procedure at a time on one thread, and every step gives its
    claim back before the next one asks, so no step of its can meet a
    holder. What reaches this is a process embedding a walk beside
    something else holding the same ledger, which is also how the tests
    reach it: by taking a hold before the walk starts.
    """

    step: str
    holder: str
    overlap: frozenset[Scope]


@dataclass(frozen=True, slots=True)
class Declined:
    """The engine does not run what the step asked for.

    Apart from `Refused`, which is a claim this walk lost, because the
    two clear differently: a conflict clears when the other walk ends,
    and this does not clear until a deployment changes or the work goes
    to a beamline that does the thing.

    Apart from `Broke`, which is what this was until the walk learned to
    tell them apart. An engine never given a routine has not failed at
    anything, and filing it as a fault sends somebody to a healthy
    beamline.
    """

    step: str
    routine: str
    cause: str


@dataclass(frozen=True, slots=True)
class Broke:
    """The seam raised. The exception is kept as two strings, not re-raised.

    `cause` is its class name and is everything the keeper is told. The
    record holds a class name and refuses more, because a message is free
    text of unknown origin heading for a row nobody can edit, and the field
    most likely to hold a path with a person's name in it. The class still
    separates a motor that would not move from a typo in an adapter.

    `message` is what the exception said, and it goes to this process's
    log and nowhere else.
    """

    step: str
    cause: str
    message: str

    @classmethod
    def of(cls, step: str, raised: BaseException) -> Broke:
        """The break of this step by what its seam raised.

        The cause is the class's own name wherever the keeper takes it, which
        is nearly always. A class can be named outside the keeper's shape, in
        another script or at a length past its bound, and a report carrying
        that name would be refused: the walk would stop at the report, and
        the execution would stay claimed with the step unreported. So the
        class's bases are tried in order instead, and `object`, which ends
        every class's ancestry, always fits.
        """
        cause = next(
            klass.__name__
            for klass in type(raised).__mro__
            if len(klass.__name__) <= EXECUTION_STEP_CAUSE_MAX_LENGTH
            and _CLASS_NAME.fullmatch(klass.__name__)
        )
        return cls(step=step, cause=cause, message=str(raised))


@dataclass(frozen=True, slots=True)
class Skipped:
    """The walk had already stopped before reaching this step."""

    step: str


@dataclass(frozen=True, slots=True)
class HandedOff:
    """The far side took the work and had not finished inside the bound.

    Not a failure and not a success. Some work a step hands over
    finishes in the time a walk can reasonably hold a claim, and some
    does not: a file transfer runs for hours, a job waits behind a
    scheduler. A seam given a bound reports this when the bound runs out
    with the work still going, which is the only honest thing left to
    say.

    It stops the walk, because every later step was written on the
    assumption that this one finished and it has not. That is the same
    reason a break stops one. Unlike a break it parks the walk rather
    than ending it: the work may yet finish, and the steps after it are
    taken back from the record once it does, so they are left unreported
    rather than skipped.

    `reference` is the far side's own name for the work, and it is what
    makes this an outcome rather than a shrug. Something watching that
    far side resolves it later, needing no claim and no walk, which is
    the division `seams` draws. A seam with nothing to put here has not
    handed work off in any sense this can report, and should raise.
    """

    step: str
    reference: str


Outcome = Done | Refused | Declined | Broke | Skipped | HandedOff
