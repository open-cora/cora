"""The four things a thinker may conclude, all four of which are written down.

Distinct classes rather than one record carrying a verdict string, which is
the move `apps/keeper` and `apps/conductor` both make: a field can be set
wrong and a class cannot, and whatever reads a conclusion keys off the class
rather than parsing a word.

## Why there are four when only one puts work forward

A proposal is positive by definition and a start by definition. So a
package whose type had only that arm would have settled the question of
what a thinker may conclude by never providing a way to conclude anything
else, and it would have settled it the same day somebody first needed the
answer to be no.

The other three are not speculative. Each is a different answer to a
different question, and whoever asked gets all four back:

    Propose   run this next
    Stop      the objective is met, and running more would be waste
    Abstain   nothing here warrants a next run that this can see
    Refer     a person should look at this

`Stop` and `Abstain` are the pair most easily collapsed and the pair it
costs most to collapse. `Stop` is a finding about the objective: it is met.
`Abstain` is a finding about the thinker: it sees no next step. One says
the work is over and the other says the thinker is out of ideas, and a
facility told the second when the first was true keeps running, while one
told the first when the second was true stops early.

## Where each of the four goes

Onto the inquiry that asked. All four land there and only `Propose` writes
anywhere else, which is the proposal it puts forward first and then names.

The three that put no work forward are the ones that most needed a record.
A thinker that looked and honestly found nothing is otherwise silence, and
so is one that was never invoked, one that died holding the question, and
one that is not running. `__main__` still prints the word for whoever is
standing there, and something that opens questions without standing over
them has only the record to read.

## Why a proposal carries runs rather than one run

Because the record takes a plan: several runs advised together, in the
order they are meant to run, which adopting it or closing a pursuit's
round composes into one procedure. A proposal of one run is a plan of one,
read the same way, so there is one shape here rather than a second class
for the longer case, and the four conclusions stay four.

Each run names its own paths. A run that reads what an earlier run wrote
names that path itself, and nothing in a run refers to another run's
result, because the procedure a plan becomes is fixed before its first
step starts and has nowhere to carry a value from one step to the next.

## What is deliberately not here

**A confidence, a score or a self-evaluation.** A thinker rating its own
conclusion produces exactly the artefact `apps/conductor` refuses at its
engine seam, where the engine's own word for how a run went was taken for
a finding about the run. A number a thinker assigns itself reads as
measurement and is assertion.

**A structured reason.** `said` is free text and is treated as free text.
Parsing it into fields here would turn whatever the inference happened to
phrase into a claim this package makes.

## The one word that may travel with any of the four

`grounds` is optional on every arm and is not a parse of `said`. It is a
word a thinking chooses from its own vocabulary, in code, to say which kind
of conclusion this was, and it reaches the inquiry beside the answer where
`said` never does. The keeper holds it only as lower-case letters and
digits with single hyphens between words, at most 64 characters, and
refuses the whole answer otherwise. So a vocabulary belongs in code where a
test can see every word, and a word built from a model's prose would cost
answers rather than add a reason.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping


class EmptyPlanError(ValueError):
    """A proposal was built with no run in it.

    Raised when the conclusion is built rather than when the record
    refuses it, because a proposal that puts nothing forward is not a
    plan the record could be wrong about: it is a thinking that decided
    to propose and then had nothing to say.
    """


@dataclass(frozen=True, slots=True)
class Run:
    """One run a proposal puts forward: an operation, and the values to run it with.

    `operation_id` and `parameters` are what the keeper takes for each run
    of a plan, in the keeper's own terms, because a plan is refused unless
    every run's parameters satisfy the schema its operation declares. That
    check happens at the keeper and is worth having there: it is what stops
    a conclusion phrased confidently from becoming a run that could not
    have worked.
    """

    operation_id: str
    parameters: Mapping[str, object]


@dataclass(frozen=True, slots=True)
class Propose:
    """Run these next, in this order.

    `runs` is the plan, and one run is a plan of one. The bound on how
    many a plan may carry is the keeper's and is not repeated here: a
    plan past it is refused there, and the refusal travels as an error
    rather than as a quieter conclusion.

    `said` does not travel with it. The proposal record deliberately carries
    no reason, and a thinker that smuggled one into a run's parameters would
    be writing unbounded free text into a table nothing can edit afterwards.
    `grounds` goes onto the inquiry with the answer, never onto the proposal.
    """

    runs: tuple[Run, ...]
    said: str
    grounds: str | None = None

    def __post_init__(self) -> None:
        if not self.runs:
            raise EmptyPlanError("a proposal puts forward at least one run, and this one has none")


@dataclass(frozen=True, slots=True)
class Stop:
    """The objective is met and a further run would be waste.

    A claim about the objective rather than about the data, and only as good
    as the objective it was given. A case assembled without one cannot
    honestly produce this, because there is nothing for it to be met.
    """

    said: str
    grounds: str | None = None


@dataclass(frozen=True, slots=True)
class Abstain:
    """Nothing here warrants a next run that this thinker can see.

    The ordinary answer, and the one a system with no way to record it
    quietly converts into silence. It reaches the inquiry like the other
    three, which is what now separates it from a thinker that was never
    asked and from one that died holding the question: the first leaves the
    inquiry open, the second leaves it claimed, and this leaves it answered.
    """

    said: str
    grounds: str | None = None


@dataclass(frozen=True, slots=True)
class Refer:
    """A person should look at this.

    Not a failure of the thinker. It is the conclusion for a case whose next
    move is a judgement the thinker is not the right thing to make, which
    includes every case where the record looks wrong rather than
    uninteresting.
    """

    said: str
    grounds: str | None = None


Conclusion = Propose | Stop | Abstain | Refer


__all__ = ["Abstain", "Conclusion", "EmptyPlanError", "Propose", "Refer", "Run", "Stop"]
