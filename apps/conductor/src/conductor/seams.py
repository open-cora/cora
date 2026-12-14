"""The four outward seams, named for what a conductor does through them.

A seam is a Protocol here and an adapter under `conductor.adapters`, so
which control library, which engine and which system of record a
deployment runs are choices it makes at its entrypoint.

None of the Protocols carries a Port suffix. Everything in this module is
a seam, so saying so distinguishes nothing, and `apps/keeper` forbids the
suffix for that reason.

## Named for the need, not for what answers it

Each name says what this package does through the seam. `Running`
hands a routine over, `Tasking` gets work this beamline owns, `Reporting`
says how that work went, and `Stopping` asks for work a step handed off
to be stopped.

A name that says what is on the other side cannot be wrong in a useful
way, because anything over there is a control system of some sort, or an
engine of some sort, or a record of some sort. A name that says what the
caller does through the seam can be wrong the moment the caller stops
doing it, which is the property worth having.

`Reporting` is the one that was already this, and it was arrived at
under pressure rather than designed: handing a walk the whole record
would have handed it two verbs it must never call. The other two are
that reasoning applied on purpose.

## Why stopping is a seam beside running rather than a verb on it

Most engines have nothing to stop. A routine that sets a record or drives
a scan finishes inside its step, so nothing it started outlives the walk,
and a verb every engine had to answer would be answered almost
everywhere with a refusal. Only an engine that hands work off leaves
something running that this system cannot see, and only that engine
holds the credential that can reach it. So stopping is a seam of its
own, `Repertoire` routes it by routine the way it routes a run, and an
engine that does not offer it is refused with `StopNotOfferedError`
rather than made to pretend.

The request to stop comes from the record, as work does, through
`Tasking.cancellations`. Nothing records that this asked: whether the far
side took the request can be read back from it, and how the work ended
reaches the record from whatever watches it, as it always did.

## Why there is no seam of its own for writing a record

There was a fourth, and a kind of step that went through it. Both are
gone, and a routine name replaced them: `set` is handed over like any
other, to whichever adapter a deployment routes it to.

The split cost more than it looked. A proposal cites an operation and
supplies parameters, so while setting was a kind rather than a routine it
was the one act an agent could not put forward. A walk had to ask which
sort of step it held before performing one. And a conductor installed one
engine, so a procedure could never reach two, which is what work spanning
a beamline and somewhere else needs. `conductor.repertoire` is what the
collapse made possible: several engines behind this seam, picked by the
routine a step names, with control among them rather than beside them.

Nothing went with it. An adapter that writes records is configured with
what it may write, the way an engine has always been configured with what
it may run, and this seam was already the shape of handing work over and
hearing how it went.

## Why claiming hands back the reporting

`Tasking.claim` returns a `Reporting` rather than a bool. A conductor
may report on an execution exactly when it has claimed that execution,
and a claim that hands back the means of reporting makes that structural
instead of a rule somebody follows. It also removes the step that used
to sit between them, where a caller took a record and an id and bound
the two itself: there is nothing left to get wrong, because the id never
passes through this package's hands.

`None` means another conductor got there first. That is the ordinary
outcome of a race that had to happen somewhere, and it is not an error.

## Why run returns what the engine said, unmapped

A scan can take a collision from a second writer and still end in the
engine's own word for success, including a six-point scan that takes four
of its readings at one position. So an engine's word for
how a run ended is a claim this system was given, not a fact it checked,
and a seam that turned `success` into a boolean here would be laundering
the claim into a conclusion one layer before anyone could see it. The
word travels verbatim and something further out decides.

## Why an index and not an id

`Reporting.step_ended` names a step by its place in the procedure, and
that is the step's identity rather than a convenience. A step has no id
of its own in the record this reports to: the position the dispatch
fixed is what identifies it, which `apps/keeper` states on the command
that takes it.

`Assignment` carries ids as well, and they are for something else
entirely. They travel out to the engine so that whatever watches that
engine can say which step a run belonged to, and they never come back
here as a way of naming one.

## Why there is no seam for the data a run produced

There was a fifth, and these four are what removing it left. The
argument for it was that an engine answering with a location has
already given the address, so nothing needs to resolve it and the
caller holding the value may as well record it.

The premise was wrong about the engine it was written for. A reporter
watching an engine of that kind resolves nothing either: it reads the
same value from the same place and records it. The two were not
dividing the work by which of them could answer. Both answered, and a
beamline running both recorded one address twice against one step.

What divides them is whether driving is required to know a thing. How
a step ended under this package's own claim cannot be known without
having driven it, and is this package's to report. Where the data went
can be read by anything watching the engine, and is not. Holding the
value at the moment a call returns is proximity rather than ownership,
and proximity is what the fifth seam mistook for a reason.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Protocol, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from conductor.outcomes import Outcome
    from conductor.procedure import Procedure


@dataclass(frozen=True, slots=True)
class Citation:
    """Which execution and which of its steps a run belongs to.

    The record's own ids, carried out to the engine so that whatever
    watches that engine can say what a run belonged to. An engine that
    copies the call it was given into what it records is what makes that
    possible, so metadata is a channel a driver can rely on for such an
    engine.

    Both travel or neither does. A reporter reads the pair and treats
    either one missing as a run somebody started by hand, so an engine
    given one key and not the other produces a record that looks
    deliberate and is wrong.
    """

    execution_id: str
    step_id: str


APPLIED_SETUP: Final = "setup"
"""The parameter a run is handed its setup under, already applied.

A step whose operation takes a setup names one by its `config` parameter
and may write over some of its settings with `override`. The keeper locks
in the revision the step will use when it dispatches the execution, and
the work intake reads that revision back with the work. What an engine
receives under this name is the result: the setup's name, the revision,
and its settings with the override already written over them.

So an engine applies settings and never resolves a setup itself. It does
not ask the keeper anything, and it cannot apply a revision other than the
one the record says the run used.

Absent when a step took no setup, or when the execution was dispatched by
a keeper that did not yet lock setups in.
"""

SETTLED: Final = ("SUCCEEDED", "FAILED")
"""The two states work that has stopped is in, either way.

This package's vocabulary and not any service's. An adapter speaking to
one maps whatever it says onto these, which is what lets a walk ask
whether work has finished without knowing who is doing it.
"""

PLACE_UNAVAILABLE: Final = "place-unavailable"
INPUT_UNUSABLE: Final = "input-unusable"
ACCESS_REFUSED: Final = "access-refused"
BEAM_LOST: Final = "beam-lost"
"""What kind of failure work that stopped as failed was, when a far side can tell.

Four words, chosen by what can be done next rather than by what any
service calls its faults. A place that could not take the work points at
another place. Input that is not there, or not in a usable form, points
back at the step that should have produced it. Access refused points at a
person, because no plan grants a permission. Beam lost points at the same
step again, once there is beam, because nothing was wrong with what it
asked for and the data it took is not worth keeping. A failure that is none of
these, or one a service does not explain, carries no kind and reads as
the work itself having failed.

An adapter raises the matching error in `FAILURE_KINDS` rather than a
refusal of its own, so the class name a walk reports is one vocabulary
whichever service answered, and whatever decides what to do next reads
four names rather than one set per service.
"""


@dataclass(frozen=True, slots=True)
class Said:
    """What a far side says about work it was given, and why.

    Two fields rather than one string, and the second is the one that
    was learned rather than designed. A service reports whether it
    managed to do the thing, which is not the same question as whether
    the thing worked, and the gap between them is where a record goes
    quietly wrong.

    Measured at this facility, twice, in two services:

    A compute task whose command read its input and exited non-zero is
    a task the service calls successful. Filing it as done would record
    a reconstruction that produced nothing.

    A transfer whose source file does not exist stays active for a
    whole day, retrying, with the reason only in a field beside the
    status. A walk reading the status alone cannot tell it from a large
    file still moving, so both end the same way and the record never
    says which happened.

    `state` is whether it has stopped and how, in the words above.
    `detail` is why, and is empty when there is nothing to add. `kind`
    is one of `PLACE_UNAVAILABLE`, `INPUT_UNUSABLE` and `ACCESS_REFUSED`
    when the far side said what sort of failure it was, and empty for
    work that succeeded or failed without saying. Which of a service's
    many answers map to which belongs to the adapter that speaks to it,
    because that is service knowledge, and this is only the shape it
    has to answer in.
    """

    state: str
    detail: str = ""
    kind: str = ""

    @property
    def is_settled(self) -> bool:
        """Whether the work has stopped, either way."""
        return self.state in SETTLED


@dataclass(frozen=True, slots=True)
class Ran:
    """What came back from asking an engine to run something.

    `engine_reference` is the name that joins. A reporter watching the
    same engine records its runs under the engine's own name for them,
    so that is what the record can be asked for later, and
    `docs/client-contract.md` holds both halves of that agreement. It is
    optional because not every engine has a name to give, and because a
    routine that opened no run has nothing to be named.

    It and `said` are the engine's account of itself, and this package
    sends neither anywhere. They come back so that whatever embedded a
    walk can read them, and a walk reports what it did rather than what
    its engine said about it. Which of the two accounts the record gets
    is not this package's to decide: the reporter watching that engine
    sends the engine's, from the same place these were read.

    `cites` is what the engine's own record says the run belonged to,
    read back out of that record wherever there is one, which is what
    gives the check below something real to compare. It is not the
    join: it is how a person reading a data catalogue finds the
    execution a run came from.

    A routine that opened no run is the one case where what was passed
    in comes back unchanged, and an adapter has to answer that way
    rather than report nothing. There is no record to read, so there is
    nothing that could disagree, and an adapter answering `None` would
    have every routine that records nothing refused as an engine that
    dropped its ids.

    `None` means a walk outside any dispatch, which had none to carry.
    """

    cites: Citation | None
    engine_reference: str | None
    said: str


class ReferenceNotCarriedError(RuntimeError):
    """An engine recorded ids other than the ones it was given.

    An adapter is expected to read these back out of what the engine
    recorded rather than echo the argument it was handed, so a mismatch
    means the engine dropped them on the way through. That matters even
    though the join runs on `engine_reference`: a reporter watching the
    engine reads the pair out of what that engine recorded to know which
    step a run belongs to, and a run missing them is one it treats as
    started by hand and files nowhere. The walk would report `Done` for
    every step regardless, which is the shape of failure this package
    exists to refuse.

    It costs one comparison here and cannot be caught at all afterwards,
    because by then the only record of what should have been carried is
    the one that did not carry it.
    """

    def __init__(self, *, routine: str, asked: Citation | None, got: Citation | None) -> None:
        self.routine = routine
        self.asked = asked
        self.got = got
        super().__init__(
            f"the run of {routine!r} was given {asked} and came back with "
            f"{got}, so nothing watching that engine can say which step the run was"
        )


class RoutineNotRunHereError(RuntimeError):
    """An engine was asked for a routine it was not given.

    Declared here rather than in the adapter that raises it, because the
    walk has to tell this apart from an engine that broke and the core
    names no adapter. Both engines in this package carry it as a base,
    and one written elsewhere raises it to be read the same way.

    Which routines a deployment runs is configuration, so this says the
    procedure asked for something this beamline does not do. That is a
    fact about where the work landed rather than a fault in it, and
    every adapter establishes it before touching anything, which is what
    makes the step refused rather than half run.
    """

    def __init__(self, routine: str, said: str) -> None:
        self.routine = routine
        super().__init__(said)


class WorkHandedOffError(RuntimeError):
    """A seam waited out its bound with the work still running.

    Declared here beside `RoutineNotRunHereError` and for the same
    reason: the walk has to tell this apart from an engine that broke,
    and the core names no adapter.

    Raised rather than returned on `Ran`, because the two are different
    things and a field would let a seam claim both. `Ran` is what came
    back from work that finished. This is work that did not, and the
    only thing worth carrying with it is where it went.

    An adapter raising this without a reference has nothing anybody can
    act on, which is why the argument is not optional.
    """

    def __init__(self, *, routine: str, reference: str) -> None:
        self.routine = routine
        self.reference = reference
        super().__init__(
            f"the run of {routine!r} was accepted as {reference} and had not "
            "finished when this conductor stopped waiting for it"
        )


class NoAnswerError(RuntimeError):
    """A far side that could not be asked about work it had already accepted.

    Declared here so that a deployment's profile can say it and an adapter
    can read it without either naming the other. A profile raises it when
    the question failed on the way, a dropped connection or an error from
    the service, and never for an answer it did not like.

    It is not a failure of the work. The work was accepted and has a
    reference, and a question that failed says nothing about whether it
    stopped. So an adapter asks again, waiting longer each time, until its
    bound runs out, and then hands the work off by its reference, which is
    what it does with work still running. Breaking the step instead would
    lose the reference while the work went on, and whatever repaired the
    step would start the same work a second time.
    """


class PlaceUnavailableError(RuntimeError):
    """The place a step named could not take the work: down, missing, misconfigured or full.

    The error for `PLACE_UNAVAILABLE`. Raised before anything is submitted
    when a service can say so up front, and once the work settles when that
    is where it says so. Another place might take the same step.
    """


class InputUnusableError(RuntimeError):
    """What a step was to read is not there, or not in a form the work can use.

    The error for `INPUT_UNUSABLE`. The same step run again reads the same
    input, so what can help is the step that should have produced it.
    """


class AccessRefusedError(RuntimeError):
    """The identity a deployment acts as may not do what the step asks.

    The error for `ACCESS_REFUSED`. No plan grants a permission, so this
    is the kind that needs a person.
    """


class BeamLostError(RuntimeError):
    """The beam a step needed was not there for all of it.

    The error for `BEAM_LOST`. Raised before anything is written when there
    is no beam to begin with, and after the work ends when the beam fell
    while it ran, however briefly and whether or not it came back: a scan
    whose frames were taken without beam is a scan to take again rather
    than to process. What it asked for was right, so the same step run
    again, with beam, is what helps.
    """


class StopNotOfferedError(RuntimeError):
    """The engine behind a routine has no way to stop work it handed off.

    Raised rather than ignored, because a request to stop that went
    nowhere and one that reached the far side read the same in a log
    otherwise. The intake asks once and does not ask again, since nothing
    about the engine changes between one turn and the next.
    """

    def __init__(self, routine: str, why: str) -> None:
        self.routine = routine
        super().__init__(f"work handed off by {routine!r} cannot be stopped from here: {why}")


FAILURE_KINDS: Final[Mapping[str, type[RuntimeError]]] = MappingProxyType(
    {
        PLACE_UNAVAILABLE: PlaceUnavailableError,
        INPUT_UNUSABLE: InputUnusableError,
        ACCESS_REFUSED: AccessRefusedError,
        BEAM_LOST: BeamLostError,
    }
)
"""The error an adapter raises for each kind of failure a far side can name."""


@dataclass(frozen=True, slots=True)
class Assignment:
    """One execution that was dispatched, in terms this package can walk.

    What `Tasking.take` hands back. The procedure is this package's own
    type, because `conduct` takes one of those and an assignment that
    needed translating at the call site would push the record's shapes
    into the core.

    `step_ids` is index-aligned with `procedure.steps`, and the
    correspondence is positional because a `Procedure` here has no ids to
    key on. Both halves are built in one adapter, in one pass, so there
    is no second writer and no later edit for them to drift across. Not
    from one response: the steps come from the procedure and their ids
    from the execution, because the two number their steps differently
    and only the execution's numbering is the one a report is keyed on.

    The ids are carried into the engine's own metadata so whatever
    watches that engine can say which step a run belonged to. They are
    not how a step is named when reporting: see the module docstring.

    `start` is the first step this walk reaches, and `stopped` says the
    walk begins already stopped. Both are for an execution an earlier
    walk parked: a step handed its work off, that walk stopped there, and
    the keeper offers the execution again once the work is reported
    stopped. The walk that takes it back starts after the steps already
    reported, and when the handed-off work did not complete it reports
    the rest skipped and ends, which is the record a walk left when it
    stopped at a failure. New work starts at nought and is not stopped,
    which is why both have defaults.
    """

    execution_id: str
    procedure: Procedure
    step_ids: Sequence[str]
    start: int = 0
    stopped: bool = False


@dataclass(frozen=True, slots=True)
class Cancellation:
    """Work a step handed off that somebody asked the record to have stopped.

    What `Tasking.cancellations` hands back. The routine is the one the
    step ran, which is how `Stopping` finds the engine that holds the
    work, and the reference is what that engine called the work when it
    handed it off. The two ids name the request, so a conductor asks the
    far side once for each.
    """

    execution_id: str
    step_id: str
    routine: str
    reference: str


@runtime_checkable
class Running(Protocol):
    """Handing a whole routine to an engine, and hearing how it went."""

    def run(self, routine: str, parameters: Mapping[str, object], cites: Citation | None) -> Ran:
        """Run a routine, carrying the ids so the run can be attributed later.

        `cites` is `None` for a procedure walked outside any dispatch,
        and an adapter given none must write no keys at all rather than
        invent values for them. A run carrying ids that name nothing is
        worse than one carrying none: the first is read as a report this
        system is owed and the second as work somebody ran by hand,
        which is what it was.
        """
        ...


@runtime_checkable
class Stopping(Protocol):
    """Asking the engine that handed work off to have it stopped."""

    def stop(self, routine: str, reference: str) -> None:
        """Ask the far side to stop the work the reference names.

        Returns once the far side took the request, which is not the work
        having stopped: a batch job leaves a queue at once, a running one
        when its scheduler gets to it, and work can finish before the
        request lands. How it ended is reported by whatever watches it.

        Raises `StopNotOfferedError` when the engine behind the routine
        cannot stop work at all, and anything else when the far side
        could not be asked, which is worth asking again.
        """
        ...


@runtime_checkable
class Reporting(Protocol):
    """Saying how one walk's steps ended, and that it is over or waiting.

    Bound to the execution being walked before it ever reaches a walk,
    so neither method names one. A walk is of exactly one execution and
    whatever handed this over knows which, which is what keeps `conduct`
    from being able to report against the wrong record.
    """

    def step_ended(self, index: int, outcome: Outcome) -> None:
        """Say how the step at that position ended.

        This is the driver's account and only the driver's. What the
        engine says about a run arrives from whatever watches that
        engine, on its own schedule, and the two are allowed to
        disagree.
        """
        ...

    def walk_ended(self) -> None:
        """Say nothing further is coming.

        Sent whether the walk ran out of steps or stopped at a failure.
        An execution left open is indistinguishable from one whose
        driver died, and the difference is worth recording.
        """
        ...

    def walk_parked(self) -> None:
        """Say the walk stopped at a step whose work is still running elsewhere.

        Sent instead of `walk_ended` when the walk stops at a handed-off
        step, and with the steps after it unreported rather than skipped:
        they were written on the assumption that the work finishes, and
        nothing has reached them yet. The execution comes back to some
        walk through `Tasking.take` once whatever watches that work
        reports it stopped, and that walk starts from the step after.

        A third verb rather than a flag on the second, because the record
        hears two different things: an execution that is over, and one
        that is waiting and will be taken back.
        """
        ...


@runtime_checkable
class Tasking(Protocol):
    """Getting work this beamline owns, and the means to report on it.

    ## Every call goes out, and none comes in

    A conductor dials out and nothing dials back. That is measured
    rather than preferred: a survey of the beamlines this is pointed at
    found each one reaching a central host and not the reverse, and it
    stays the shape even where the reverse is reachable, because the
    alternative is an inbound port and a second credential at every
    beamline so that something can authenticate to a thing that moves
    motors.

    ## Waiting is not polling

    `take` is a long poll: it is given how long it may block and returns
    the moment work appears or the wait runs out. An idle conductor
    holds one connection rather than asking every few seconds, and a
    dispatch reaches it in milliseconds.
    """

    def take(self, beamline: str, runs: frozenset[str], wait: float) -> Assignment | None:
        """Ask for one execution this conductor could walk, dispatched here
        and unclaimed, or parked here and ready to be taken back.

        Ready work comes first, so a walk that parked at a transfer is
        continued before new work starts and a plan in flight finishes
        rather than waiting behind every dispatch made after it. Its
        assignment carries where the walk got to: see `Assignment`.

        Blocks for up to `wait` seconds. `None` means nothing arrived in
        that window, which is most of what an idle beamline gets, and is
        not an error. `wait` is a socket bound rather than a latency
        budget: nothing coming back never means there is none, and the
        caller asks again.

        Given a beamline rather than filtering afterwards, because a
        claim is a write with nothing to undo it and a conductor that
        claimed work belonging to another beamline has driven hardware
        it does not own.

        `runs` is that same sentence about the other half of the
        assignment. It is every routine this conductor's engine has, and
        what comes back is only the work whose every run step names one
        of them. A conductor that claimed a routine it cannot run has
        not driven anything, but it has spent the execution: the step is
        refused, the walk reports and ends, and whatever could have
        driven it never sees the work again.

        Empty is a conductor with no engine, which is a supported
        arrangement rather than a broken one, and it is offered only the
        procedures made of sets. The matching is a subset rather than an
        overlap, because a claim is taken once for the whole traversal
        and running some of the steps is no better than running none.
        """
        ...

    def cancellations(self, beamline: str) -> Sequence[Cancellation]:
        """Every request at this beamline to stop work a step handed off, not yet ended.

        Answered at once rather than held, because it is asked between two
        held requests for work, and a request to stop lands at the next of
        those: within one held wait for an idle conductor, and after the
        walk in progress for a busy one. Requests the work's engine has
        already reported an ending for are left out, since there is
        nothing left to stop, and so are executions no longer parked.
        """
        ...

    def claim(self, execution_id: str) -> Reporting | None:
        """Take that execution, and get back the way to report on it.

        `None` means something else claimed it first, which is ordinary
        and not a failure: nothing reserves an assignment for whoever
        read it, two conductors seeing one execution is expected, and
        this is what settles it. Exactly one caller gets a `Reporting`.
        """
        ...


__all__ = [
    "ACCESS_REFUSED",
    "APPLIED_SETUP",
    "BEAM_LOST",
    "FAILURE_KINDS",
    "INPUT_UNUSABLE",
    "PLACE_UNAVAILABLE",
    "AccessRefusedError",
    "Assignment",
    "BeamLostError",
    "Cancellation",
    "Citation",
    "InputUnusableError",
    "NoAnswerError",
    "PlaceUnavailableError",
    "Ran",
    "ReferenceNotCarriedError",
    "Reporting",
    "RoutineNotRunHereError",
    "Running",
    "Said",
    "StopNotOfferedError",
    "Stopping",
    "Tasking",
    "WorkHandedOffError",
]
