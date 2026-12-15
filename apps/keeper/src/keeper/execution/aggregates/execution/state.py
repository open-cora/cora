"""Execution state, its value objects, and its domain errors.

An Execution is one traversal of a procedure: the record this system opens when
it dispatches one, and how far the thing driving it got.

## What an execution is

An execution is one traversal of a procedure, and a procedure is a
routine composed here: sets and runs in an order, each declaring
the devices it touches.

What it counts is steps and not runs, because most steps cause no run in
any engine at all. A set drives a motor and opens nothing, so a record
kept in runs would lose every step that was not one, which is most of
them. Where a step did open one, the engine's own name for it rides on
the step, as `engine_reference`.

## What is copied onto the record, and what is cited

An execution holds a step of its own for every step of the procedure it
was handed, and each of those carries two things: a sentence describing
what was asked for, and the id of the composed step it came from.

The sentence is copied because the record has to stay readable on its
own, and because the fold is pure and cannot load another stream to
build one. The count has to be here for the same reason: the outcomes
need somewhere to land, so the length of the list rides the genesis.

Everything else is cited rather than copied. `procedure_step_id` reaches
the whole definition, so anything asking what a step was actually asked
to do reads the operation, the parameters and the declared scopes from the
procedure instead of from whichever of them was copied across. A copy
per question would be a field, a payload key and a migration each time,
and the thing it protects against, a definition changing under a record
that already cited it, cannot happen: nothing edits a procedure's steps,
retiring it included. Changing a routine means composing another one.

The execution also cites `procedure_id`, which says where the work was
composed. That is not the same fact as the per-step reference and
neither is derivable from the other, because knowing the procedure does
not say which of its steps a given step of this traversal is.

## Three vocabularies on one record, and none of them is the others

A reader arriving here meets three sets of words for "how it is going",
and the fastest way to be confused is to meet them one at a time.

    ExecutionStatus   how far the traversal got
                      Dispatched, Claimed, Running, Parked, Ready,
                      Ended

    StepOutcome       what the driver observed of one step
                      Done, Refused, Broken, Skipped, HandedOff

    EngineState       what the engine said about the run one
                      run step opened
                      Running, Paused, Completed, Aborted, Failed

The first is this system's own and is new with the dispatch. The second
belongs to whatever drove the step. The third is the engine's, relayed
by whatever watches it, and is the only one of the three this system did
not choose: see `EngineState` for whose lifecycle it is.

They sit on different things: the status on the execution, the outcome
and the engine state on each step. The last two are two observers of one
step and are allowed to disagree, which is the section further down.

There is a fourth list, and it is a command's rather than a record's.
`EngineReport` is the six verbs a caller sends to move `EngineState`,
six against five because a start and a resume both land in `RUNNING` and
the caller says which it meant rather than this system inferring it.

## Why a step's outcome is not a status

It is derived in the fold, from which of the four step events landed,
rather than read off a payload. An outcome written onto a payload could
contradict the event it rode in on, and the fold would have to pick a
winner.

The four are not degrees of success. `DONE` means the seam returned
without raising and says nothing about whether the science worked, and it
is the one word here most likely to be read as more than it is.
`REFUSED` is the only good news in the set: a claim conflict stopped the
step before it touched anything. `BROKEN` means the seam raised.
`SKIPPED` means the execution had already stopped before reaching this
step.

## Why a broken step keeps a class name and not a message

The exception's type is recorded and its message is not. A message from
a driver is free text of unknown provenance heading for a row nobody can
edit, which is the field most likely to end up holding a path with a
person's name in it. The type separates a motor that would not move from
a typo in an adapter, which is the distinction a reader actually needs,
and the message stays in the logs of whatever was driving.

The rule is held at the report rather than left to the driver. A cause
that is not a bare identifier is refused, so a client that sends its
message is told so at once instead of being taken at its word, which is
how the record came to hold messages while nothing checked.

Those rows stay as they were written, because nothing edits an event.
So the fold reads a cause back without checking it, where it checks the
name and the steps again on the way out of the log: a check there would
make every execution holding one of them unreadable. A reader can
therefore meet a cause that is a class name followed by its message, on a
step that broke before the report was checked, and has to show it as
text rather than treat it as a name.

## Why there is a status, when nothing else in this tree has one

Every other aggregate here is free of transient states, because there is
no moment where a command has arrived and its event has not: a handler
decides and appends in one call. That holds for a record of something
somebody else did. It stops holding the moment this system dispatches.

Dispatching means waiting. An execution exists from the instant it is handed
out, and nothing is driving it until something says so, which is a state
the record has to be able to be in. So `DISPATCHED` is the first genuine
transient in this tree, and it is one on purpose rather than by
oversight.

    Dispatched   the record exists and nothing has taken it up
    Claimed      something said it is driving this
    Running      at least one step has been reported
    Parked       its driver stopped at a step whose work is still
                 running elsewhere, and will take it back
    Ready        that work has stopped, so a driver may take it back
    Ended        a close was reported

Derived in the fold from which events the stream carries, so it cannot
disagree with the history behind it.

`DISPATCHED` standing for a week says nothing was ever claimed; it does
not say the dispatch failed. Telling those apart needs something watching
the clock, which is the same answer a run whose engine died gets, and it
is not another value.

## Parked is not orphaned

An execution whose driver died reads as `RUNNING` with steps unreported,
and stays that way. A parked one has stopped too, and says why: a step
handed its work to somewhere that holds it for longer than a driver
waits, the driver said so, and the rest of the steps were written on the
assumption that work finishes. So the walk is waiting, not over, and the
steps after the handed-off one carry no outcome because nothing has
reached them yet.

`READY` is derived rather than reported. Nothing outside says an
execution is ready: whatever watches the far side reports how the
handed-off work ended, on the axis it always used, and the fold reads
that report against the step the execution parked at. Any of the three
endings makes it ready, because ready means a driver may take it back
and not that the work went well. A driver that finds the work did not
complete reports the rest as skipped and closes the execution, which is
the record a walk left before parking existed.

## The setup a step runs with is pinned at dispatch

A run of an operation that takes a setup names one by its `config`, and a
setup is revised. So the name alone does not say which values a step was
asked to run with: revision 3 at dispatch and revision 5 by the time a
conductor reads it are different values under one name. Dispatch settles
it, by resolving each such step's setup to the revision that was latest
then and writing the pair down, and the step carries it from then on as
`setup`. A revision written afterwards changes nothing an execution
already dispatched was asked for.

## No reference of its own

An earlier shape had the driver mint a name for the execution before its first
step, because at that moment there was no handle to refer to. Under a
dispatch there is: this system creates the record first, so the execution's id
is the handle, and it is the id a driver carries into whatever it asks an
engine to run.
"""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from keeper.shared.bounded_text import bounded_name

EXECUTION_PROCEDURE_NAME_MAX_LENGTH = 200
"""How long a procedure's name may be after trimming.

The same bound an operation name carries, because the two are the same kind of
thing: a name some other system minted for a routine, stored whole.
"""

EXECUTION_BEAMLINE_MAX_LENGTH = 100
"""How long the beamline an execution was dispatched to may be.

The same bound the procedure puts on the value this is copied from,
declared again for the reason the name bound is declared again: two
aggregates, two declarations, and nothing stopping one from moving.
"""

EXECUTION_STEP_MAX_LENGTH = 500
"""How long one step's description may be after trimming.

Longer than a name because a step describes itself rather than being
labelled: what it does, to which record, over which devices.
"""

EXECUTION_MAX_STEPS = 1000
"""How many steps one execution may hold.

A bound rather than a limit anyone is expected to reach. It is here
because the whole list rides the genesis event, so an unbounded
procedure is an unbounded row in a table nothing can edit.

A routine with more steps than this is one an engine should be running.
A conductor composes steps that each declare the devices they touch,
which is worth its cost for tens of steps and is the wrong shape for a
raster with thousands.
"""

EXECUTION_STEP_CAUSE_PATTERN = "^[A-Za-z_][A-Za-z0-9_]*$"
"""The shape a broken step's cause is held to: a bare identifier.

Letters, digits and underscores, not starting with a digit, which is a
class name with nothing qualifying it and nothing after it. ASCII only,
although some languages let a class be named in other scripts: what this
keeps out is text, and the narrower alphabet keeps out more of it.

Not trimmed. A cause with a space at either end is refused rather than
repaired, because the thing that sent it was not sending a class name.
"""

EXECUTION_STEP_CAUSE_MAX_LENGTH = 200
"""How long a broken step's cause may be.

The bound a procedure's name carries, because a cause is the same kind of
thing: a name some other system minted, stored whole. An identifier has no
length of its own, so without this a cause would be an unbounded row in a
table nothing can edit, whatever its alphabet.
"""


class InvalidExecutionProcedureNameError(ValueError):
    """A procedure name was empty, whitespace-only, or over the length bound."""

    def __init__(self, value: str) -> None:
        super().__init__(
            f"Procedure name must be 1 to {EXECUTION_PROCEDURE_NAME_MAX_LENGTH} characters "
            f"after trimming (got {len(value.strip())})"
        )


class InvalidExecutionBeamlineError(ValueError):
    """A beamline was empty, whitespace-only, or over the length bound."""

    def __init__(self, value: str) -> None:
        super().__init__(
            f"Beamline must be 1 to {EXECUTION_BEAMLINE_MAX_LENGTH} characters "
            f"after trimming (got {len(value.strip())})"
        )


class InvalidExecutionStepsError(ValueError):
    """The step list was empty, too long, or held a step that was neither.

    One error for three failures because all three say the same thing to
    a caller: the list of steps sent is not one this system will store.
    The message names which of the three it was.
    """


class InvalidStepReportError(ValueError):
    """A step report carried a detail that does not belong to its outcome.

    Each outcome has exactly one shape: a done step may name the run it
    opened, a broken step names the class of what was raised, and a
    refused or skipped step names nothing. A report carrying a cause
    alongside a done outcome is a caller that has confused two of them,
    and dropping the field quietly would lose whichever one was right.

    A cause that is more than a class name is refused here too, for the
    reason the module docstring gives, and the message says what a cause
    must be without quoting the one sent. The caller already holds that
    text, and a refusal quoting it would carry it one hop further, into
    whatever logs the refusal.

    A `ValueError` because it says the input was never well-formed,
    rather than that a rule about existing state was broken, which is
    the split that sends this to 400 and the errors below to 404 and
    409.
    """


class EngineState(StrEnum):
    """Where the engine run a run step opened has got to.

    The second of two claims about one step, and the reason they are two
    rather than one. A step's `outcome` is what the driver observed: the
    call returned, raised, or was stopped by a claim conflict before it
    touched anything. This is what the engine said about itself, relayed
    by whatever watches that engine.

    The two can disagree, and the disagreement is the point. A run whose
    data a second writer corrupted can still end in the engine's own word
    for success, so neither observer is reliable and collapsing them
    would make this system pick a winner between two claims it cannot
    check. A set carries None
    here, because a set opens no run for anything to watch.

    Five values, and they are one engine's lifecycle rather than a
    universal one. They arrived from the engine this system was first
    built against, relayed by whatever watches it, and nothing checks
    that a second engine has the same five.

    An engine that cannot be paused simply never reports two of them.
    That costs nothing, because every terminal report is reachable from
    `RUNNING` directly, so the machine below accommodates an engine with
    no pause without a value going unused in a way anything notices. What
    would need more than a value is an engine with a state none of these
    covers, and that is a change to this enum, its reports and the
    transitions between them rather than an extension of any of them.
    """

    RUNNING = "Running"
    PAUSED = "Paused"
    COMPLETED = "Completed"
    ABORTED = "Aborted"
    FAILED = "Failed"

    @property
    def is_terminal(self) -> bool:
        """Whether the engine can say nothing further about this run."""
        return self in (EngineState.COMPLETED, EngineState.ABORTED, EngineState.FAILED)


class EngineReport(StrEnum):
    """What an engine is being reported to have done to one step's run.

    Six values where `EngineState` has five, and the extra one is the
    reason this is a separate type rather than the state reused. A resume
    puts the run back into `RUNNING`, so a caller sending the state alone
    would be saying the same word for starting a run and for carrying one
    on, and this system would have to infer which from what it already
    held. Inference is exactly what the class-per-event rule exists to
    avoid, so the caller says which.

    This is the discriminator on a command, and commands are refusable,
    which is why a value is acceptable here and not on the events it
    produces. `ReportExecutionStep` draws the same line for the same reason.
    """

    STARTED = "Started"
    PAUSED = "Paused"
    RESUMED = "Resumed"
    COMPLETED = "Completed"
    ABORTED = "Aborted"
    FAILED = "Failed"


class StepRunCannotBeReportedError(Exception):
    """An engine-state report does not follow the one before it.

    Covers the whole state machine in one class, because every failure in
    it says the same thing to a caller: the engine's account of this run
    does not line up with what this system was already told. The message
    names the step, the state it is in, and the one that was reported.

    One class rather than a conflict class per verb. R6 is about not
    collapsing several verbs into one class, and this is one slice taking
    a discriminator, so the verb is a value rather than a call site. Five
    classes would be five names for one refusal nobody can tell apart by
    `isinstance`.

    A 409 and not a 400, which is the correction that matters to whoever
    relays these. The split `InvalidStepReportError` states is that a
    `ValueError` says the input was never well-formed and the other
    classes say a rule about existing state was broken. This is the
    second kind: the report is perfectly well-formed and disagrees with
    what the record already holds. Filed as a 400 it made every
    redelivery of a document look like a malformed request, which is the
    one failure a reporter draining a stream should expect and the one it
    must not alert on.
    """

    def __init__(self, step_id: UUID, *, holds: "EngineState | None", got: str) -> None:
        was = holds.value if holds is not None else "nothing reported yet"
        super().__init__(f"Step {step_id} has {was} from its engine, so {got} does not follow")
        self.step_id = step_id
        self.holds = holds
        self.got = got


class ExecutionStepNotFoundError(Exception):
    """A report named a step id this execution does not hold.

    Distinct from `ExecutionStepOutOfRangeError`, which is the same mistake
    made positionally. Both are 404s and both mean the caller is talking
    about a step that is not there; they stay apart because one names an
    index and the other an id, and the message a reader needs differs.
    """

    def __init__(self, execution_id: UUID, step_id: UUID) -> None:
        super().__init__(f"Execution {execution_id} holds no step {step_id}")
        self.execution_id = execution_id
        self.step_id = step_id


class ExecutionStatus(StrEnum):
    """How far an execution has got, as this system has been told.

    Values are PascalCase strings so a log line or a response body reads
    without a mapping step.

    Derived in the fold from which events the stream carries, never
    stored. A status written onto a payload could contradict the event it
    rode in on, and the fold would have to pick a winner.

    Five live and one terminal, and the split is `is_terminal` rather
    than the shape of the word. `CLAIMED` and `PARKED` are past
    participles and the execution has not ended, so a reader inferring
    the split from the grammar would get it wrong. `EngineState` splits
    the same way and for the same reason, where `PAUSED` is the
    participle that does it.

    `PARKED` and `READY` are the two a driver takes back rather than
    takes up. A parked execution is waiting on work a step handed off,
    and becomes `READY` when whatever watches that work reports it
    stopped. See the module docstring for why the second is derived.
    """

    DISPATCHED = "Dispatched"
    CLAIMED = "Claimed"
    RUNNING = "Running"
    PARKED = "Parked"
    READY = "Ready"
    ENDED = "Ended"

    @property
    def is_terminal(self) -> bool:
        """Whether no further event can land on an execution in this status.

        Written as a positive list of the terminals rather than as the
        complement of the live ones, because "terminal" is what the
        property is called and a reader should not have to invert it.
        """
        return self is ExecutionStatus.ENDED


class ExecutionNotFoundError(Exception):
    """A command or query named an execution id with no stream behind it."""

    def __init__(self, execution_id: UUID) -> None:
        super().__init__(f"Execution {execution_id} not found")
        self.execution_id = execution_id


class ExecutionAlreadyExistsError(Exception):
    """An execution was reported against an id that already has a stream."""

    def __init__(self, execution_id: UUID) -> None:
        super().__init__(f"Execution {execution_id} already exists")
        self.execution_id = execution_id


class ExecutionAlreadyEndedError(Exception):
    """Something arrived for an execution that has already been closed.

    Raised by the step report, the parking and the ending, which is why it
    names none of them. An execution that has ended takes nothing further:
    the record is what it was when it closed, and a late step would rewrite
    history that a reader may already have acted on.
    """

    def __init__(self, execution_id: UUID) -> None:
        super().__init__(f"Execution {execution_id} has already ended")
        self.execution_id = execution_id


class ExecutionCannotBeClaimedError(Exception):
    """A claim arrived for an execution that is not waiting to be taken up.

    Refused from every status but `DISPATCHED` and `READY`, and the cases
    behind that are worth telling apart, which is why the status rides the
    error.

    A second claim on a `CLAIMED` execution is two drivers believing they own
    one traversal, which is the failure this status exists to make
    visible. Nothing here can stop the second driver from moving a motor;
    what it can do is refuse to record that the execution was taken up twice,
    so the disagreement is in the log rather than only at the beamline.

    A claim on a `PARKED` execution is early: a step's work is still
    running somewhere, and the steps after it were written on the
    assumption that it finishes. A claim on an `ENDED` execution is late
    rather than contested.
    """

    def __init__(self, execution_id: UUID, status: "ExecutionStatus") -> None:
        super().__init__(f"Execution {execution_id} cannot be claimed: it is {status}")
        self.execution_id = execution_id
        self.status = status


class ExecutionCannotBeParkedError(Exception):
    """A driver asked to park an execution that has nothing to wait on.

    Two cases, and the status that rides the error tells them apart. An
    execution already `PARKED` or `READY` was parked once, so a second
    request is either a repeated send or two drivers each believing they
    stopped one walk, and neither should be told it worked. Any other live
    status means the last step reported was not handed off: the walk is
    not waiting on anything, and an execution parked on nothing would
    wait for good, because no report could ever make it ready.

    `last` is the outcome of the step furthest along the list that has
    one, or None when nothing has been reported, which is what a message
    about the second case needs to say what the walk got to instead.
    """

    def __init__(
        self, execution_id: UUID, status: "ExecutionStatus", *, last: "StepOutcome | None"
    ) -> None:
        if status in (ExecutionStatus.PARKED, ExecutionStatus.READY):
            said = f"it is {status} already"
        elif last is None:
            said = "no step has been reported, so nothing was handed off for it to wait on"
        else:
            said = f"its last reported step is {last}, so nothing is handed off for it to wait on"
        super().__init__(f"Execution {execution_id} cannot be parked: {said}")
        self.execution_id = execution_id
        self.status = status
        self.last = last


class ExecutionStepCannotBeCancelledError(Exception):
    """A request to cancel named a step whose work is not there to stop.

    One class for every reason, because each says the same thing to a
    caller: nothing is waiting on this step's work, or a request for it
    already stands. The message says which: the execution is not parked,
    the step named is not the one it is parked at, its engine has already
    ended the work, or a cancel was asked for already.

    Refused twice rather than taken twice, because a second request adds
    nothing a driver acts on and would read as a second person asking.
    """

    def __init__(self, execution_id: UUID, step_id: UUID, why: str) -> None:
        super().__init__(f"Execution {execution_id} cannot cancel step {step_id}: {why}")
        self.execution_id = execution_id
        self.step_id = step_id
        self.why = why


class ExecutionStepOutOfRangeError(Exception):
    """A step was reported at an index the execution's step list does not have.

    The step list is fixed at the genesis, so this means the caller and
    the record disagree about what is being walked. Reporting it as a
    refusal rather than growing the list is deliberate: an execution whose
    steps could be appended to afterwards would have no honest answer to
    how many were never reached.
    """

    def __init__(self, execution_id: UUID, index: int, step_count: int) -> None:
        super().__init__(
            f"Execution {execution_id} has {step_count} steps, so step {index} is not one of them"
        )
        self.execution_id = execution_id
        self.index = index
        self.step_count = step_count


class ExecutionStepAlreadyReportedError(Exception):
    """A step already has an outcome, and a second one arrived for it.

    Refused rather than accepted as a correction. An outcome is what the
    driver observed at the time, and a second reading of one step is
    either a repeated send, which the idempotency wrapper is there to
    absorb, or two drivers reporting one execution, which is a fault worth
    surfacing rather than resolving by last-write-wins.
    """

    def __init__(self, execution_id: UUID, index: int) -> None:
        super().__init__(f"Step {index} of execution {execution_id} has already been reported")
        self.execution_id = execution_id
        self.index = index


class ExecutionStepCannotBeReportedError(Exception):
    """A step was reported for an execution that is parked.

    A parked execution's driver said it stopped walking until a handed-off
    step's work stops, so a step reported now is a driver walking past work
    that has not finished, which is the hazard parking exists to prevent:
    every later step was written on the assumption that the one before it
    did. The way back is to claim the execution once it is `READY`.

    Refused rather than recorded, which looks like the opposite of the rule
    that a claim is not a gate on reporting, and is the same rule read the
    other way. That one declines to enforce an ordering the log does not
    hold. This one is an ordering the log does hold, because the driver
    wrote it there, exactly as an ending is.

    The status rides the error although only `PARKED` raises it, so a
    caller reads the reason off the refusal rather than off a second read.
    """

    def __init__(self, execution_id: UUID, index: int, status: "ExecutionStatus") -> None:
        super().__init__(
            f"Step {index} of execution {execution_id} cannot be reported: the execution is "
            f"{status}, waiting on work a step handed off, and is taken back by a claim once "
            "that work stops"
        )
        self.execution_id = execution_id
        self.index = index
        self.status = status


class StepOutcome(StrEnum):
    """How one step of an execution ended.

    Values are PascalCase strings so a log line or a response body reads
    without a mapping step.

    Every value is terminal on this axis, which is the driver's. A step
    does not pause and does not resume: whatever drove it either
    returned, was refused before it started, raised, was never reached,
    or handed the work somewhere else and stopped waiting for it.

    The last of those is terminal in a narrower sense than the other
    four, and the difference is worth stating. `HANDED_OFF` closes what
    the driver can say, not what happened: the work is still running when
    the word is written. What it ran to is an engine report against the
    same step, which is a different axis and arrives from whatever
    watches that engine. The reference the outcome carries is what joins
    the two.
    """

    DONE = "Done"
    REFUSED = "Refused"
    BROKEN = "Broken"
    SKIPPED = "Skipped"
    HANDED_OFF = "HandedOff"


@bounded_name(
    max_length=EXECUTION_PROCEDURE_NAME_MAX_LENGTH,
    error_class=InvalidExecutionProcedureNameError,
)
@dataclass(frozen=True)
class ExecutionProcedureName:
    """The name the routine this execution traversed was composed under.

    Trimmed and length-bounded on construction, so the check runs both
    in the decider on the way in and in the evolver on the way back out
    of the log.

    Not a reference to anything. Nothing holds procedures, so two executions
    naming the same procedure are two records that happen to agree, and
    this system cannot say they traversed the same steps. The step list
    on each record is what can be compared.
    """

    value: str


@bounded_name(max_length=EXECUTION_BEAMLINE_MAX_LENGTH, error_class=InvalidExecutionBeamlineError)
@dataclass(frozen=True)
class ExecutionBeamline:
    """Which beamline this traversal was dispatched to.

    Copied off the procedure at dispatch, and bounded here as well as
    there for the reason the procedure name is: the two bounds are
    declared on two aggregates and nothing stops one moving.

    This is the only copy in this aggregate that exists for a query. The
    work intake reads a page of dispatched executions for one beamline,
    which is a filter over many rows, so the value has to be on the row
    rather than one reference away. A copy answering one reader's
    question about one row would be the mistake `DispatchedStep` records
    having made and undone.
    """

    value: str


@dataclass(frozen=True)
class DispatchedStep:
    """One step as the genesis fixes it: its id, what it does, what it runs.

    The id is minted at dispatch and rides the genesis payload, because
    the fold is pure: an id invented while replaying would differ on
    every replay, and a record other aggregates point at cannot move.

    A step gets an id at all so that something outside can name one.
    A dataset is produced by one run, not by a whole traversal,
    and `(execution_id, index)` would be a pointer into the interior of
    another aggregate rather than a handle: it cannot be fetched, and
    checking it exists means folding the whole execution and bounds-checking
    an integer.

    `procedure_step_id` is that same reasoning carried one step further.
    Naming a step is only half of what a context outside this one needs;
    the other half is being able to ask something about it. This field is
    the whole of that answer: it names the composed step this one was
    dispatched from, so a reader reaches the operation, the parameters and the
    declared scopes rather than whichever of them somebody thought to
    copy across.

    A copy of one field would have been cheaper and is what this held
    first. It was replaced because every new question about a step would
    have meant a new field, a new payload key and a new migration, and
    because the sentence in `describes` already carries the same fact in
    a form nothing should parse.

    Never None, where the copied operation id was. A set comes from a
    composed step as surely as a run does, so every step here
    has a definition to point at, and it is the definition that says
    which kind it was.

    Not the same id as `id`. That one names this traversal's step, which
    is what Custody and Counsel point at; this one names the definition,
    which is shared by every execution of the procedure. They cannot be
    collapsed, because one procedure is dispatched many times.
    """

    id: UUID
    describes: str
    procedure_step_id: UUID


def validated_steps(raw: tuple[DispatchedStep, ...]) -> tuple[DispatchedStep, ...]:
    """Trim a step list and refuse one this system will not store.

    Called on the way in by the decider and on the way out by the
    evolver, which is the same both-directions check a value object
    gives. A function rather than a value object because the thing being
    validated is the list, and a type per step would have to be unwrapped
    at every place a reader wants the text.

    The ids are not checked for uniqueness. They are minted one call
    apiece from the same generator that mints every other id here, so a
    collision would mean that generator is broken, and a check would be
    testing the chassis on every fold.
    """
    if not raw:
        msg = (
            "An execution must name at least one step, "
            "because an execution of nothing records nothing"
        )
        raise InvalidExecutionStepsError(msg)
    if len(raw) > EXECUTION_MAX_STEPS:
        msg = (
            f"An execution may hold at most {EXECUTION_MAX_STEPS} steps "
            f"and this one names {len(raw)}; "
            "a routine that long belongs to an engine rather than to a conductor"
        )
        raise InvalidExecutionStepsError(msg)
    trimmed = tuple(
        DispatchedStep(
            id=step.id,
            describes=step.describes.strip(),
            procedure_step_id=step.procedure_step_id,
        )
        for step in raw
    )
    for index, step in enumerate(trimmed):
        if not step.describes:
            msg = f"Step {index} describes nothing after trimming"
            raise InvalidExecutionStepsError(msg)
        if len(step.describes) > EXECUTION_STEP_MAX_LENGTH:
            msg = (
                f"Step {index} is {len(step.describes)} characters "
                f"and the bound is {EXECUTION_STEP_MAX_LENGTH}"
            )
            raise InvalidExecutionStepsError(msg)
    return trimmed


@dataclass(frozen=True)
class PinnedSetup:
    """The setup one step runs with, at the revision that was latest when it was dispatched.

    A setup id and a revision number, and nothing copied out of the
    revision. The values are one read away, at `GET /setups/{setup_id}`
    with the revision named, and a revision is never edited, so the
    reference cannot come to mean other values than the ones the step was
    dispatched with.
    """

    setup_id: UUID
    revision: int


@dataclass(frozen=True)
class SetupPin:
    """One dispatched step, and the setup revision it was pinned to.

    The pairing rides an event rather than living on `DispatchedStep`, for
    the reason the event module gives: the geneses already in the log were
    written before setups existed, and a field bolted onto the genesis would
    be a second shape of one event.
    """

    step_id: UUID
    setup: PinnedSetup


@dataclass(frozen=True)
class ExecutionStep:
    """One step of an execution, as the fold leaves it.

    `describes` comes from the genesis and never changes. Everything else
    is None until an outcome lands, and each field belongs to exactly one
    outcome: `engine_reference` to a step that was done and opened a run
    or to one handed off, `cause` to a break. A step that was
    refused or skipped adds nothing at all.

    `engine_reference` is the one field two outcomes share, and they
    need it for different reasons. A done step carries it so a reader
    can find what the run produced; an handed-off step carries it
    because it is the only way anything learns how the work ended, which
    is why that outcome requires one and this one does not.

    A refusal carries no detail, and that is a boundary rather than a
    gap. Which step held the device and which scopes collided are facts
    about a ledger that lives in the driver's process, is not durable by
    its own argument, and names things this system neither mints nor
    resolves. Nothing here can act on either, so carrying them would be
    keeping a driver's working notes in an append-only table.

    `engine_reference` is what the engine calls the run this step caused,
    and it is a correlation hint rather than a key. Nothing here checks
    that such a run exists, and nothing could: whatever watches the
    engine records that run on its own schedule, so at the moment a step
    is reported the run it caused may not be recorded anywhere yet.

    `cause` is an exception's class name, never its message. See the
    module docstring, which also says why a step that broke before the
    report was checked can hold both.

    `engine_state` is the other observer. Everything above it is what the
    driver saw; this is what the engine said about the run the step
    opened, relayed by whatever watches that engine. It is None on a set
    and on a run nothing has reported yet, and it can disagree
    with `outcome`, which is why they are two fields.

    `procedure_step_id` is the one field here that says what the step was
    asked to do rather than how it went. It comes off the genesis with
    `describes` and never changes. See `DispatchedStep`.

    `cancel_requested` says somebody asked for the work this step handed
    off to be stopped. It is not an outcome and not an engine state: the
    work goes on being whatever its engine last said until whatever
    watches it reports how it ended, aborted when the request took.

    `setup` says what values it was asked to do it with, for a run of an
    operation that takes a setup: the setup its `config` named and the
    revision dispatch pinned. None for every other step, and for every step
    of an execution dispatched before setups were pinned, which the record
    cannot tell apart and does not need to: in both, nothing was pinned.
    """

    id: UUID
    describes: str
    procedure_step_id: UUID
    outcome: StepOutcome | None = None
    engine_reference: str | None = None
    engine_state: EngineState | None = None
    cause: str | None = None
    setup: PinnedSetup | None = None
    cancel_requested: bool = False

    @property
    def is_reported(self) -> bool:
        """Whether an outcome has landed for this step."""
        return self.outcome is not None


@dataclass(frozen=True)
class Execution:
    """One traversal of a procedure, as the fold leaves it.

    `procedure_id` is a reference to a sibling stream in this same
    context, not a copy of it. Nothing edits a procedure's steps, retiring
    it included, so the reference stays true to what was dispatched.

    `beamline` is copied off the procedure too, and it is the one field
    here that exists for a query rather than for a reader. The work
    intake asks for every dispatched execution at one beamline, and a
    citation cannot be followed per row: the summary row has to be
    filterable by itself. See the module docstring.

    `procedure_name` and `steps` are copied off that procedure at
    dispatch and not read back through the reference. The fold is pure
    and cannot load another stream, so the length of the step list has to
    ride the genesis for the outcomes to have anywhere to land. Once the
    count is there the descriptions cost one string each and save every
    reader a second read.

    `steps` is index-aligned with the list the genesis carried, and stays
    the same length for the life of the stream.

    `status` is the only field the fold computes rather than copies. See
    the module docstring for why it is derived from the event type and
    not read off a payload.
    """

    id: UUID
    procedure_id: UUID
    procedure_name: ExecutionProcedureName
    beamline: ExecutionBeamline
    steps: tuple[ExecutionStep, ...]
    routines: tuple[str, ...]
    status: ExecutionStatus

    @property
    def ended(self) -> bool:
        """Whether a close was reported.

        Not whether every step was. An execution that stopped at its first
        failure reports the rest as skipped and then ends, so the two are
        different facts and both are readable.
        """
        return self.status.is_terminal

    @property
    def step_count(self) -> int:
        """How many steps the execution was asked to perform."""
        return len(self.steps)

    @property
    def reported_count(self) -> int:
        """How many steps have an outcome.

        Short of `step_count` on an execution still in flight, and short of it
        on one that ended without reporting the rest, which is what a
        record left behind by a driver that died looks like.
        """
        return sum(1 for step in self.steps if step.is_reported)

    @property
    def last_reported(self) -> ExecutionStep | None:
        """The step furthest along the list that has an outcome, or None before any.

        Furthest by position and not latest by arrival. A driver walks in
        order and reports each step as it ends, so the two agree for every
        walk this system has seen, and position is what the fold can read
        without a clock.

        On a parked execution this is the step it waits on. Parking is
        refused unless this step was handed off, and a parked execution
        takes no step report, so the answer holds still until a driver
        takes the execution back.
        """
        return next((step for step in reversed(self.steps) if step.is_reported), None)


__all__ = [
    "EXECUTION_BEAMLINE_MAX_LENGTH",
    "EXECUTION_MAX_STEPS",
    "EXECUTION_PROCEDURE_NAME_MAX_LENGTH",
    "EXECUTION_STEP_CAUSE_MAX_LENGTH",
    "EXECUTION_STEP_CAUSE_PATTERN",
    "EXECUTION_STEP_MAX_LENGTH",
    "DispatchedStep",
    "Execution",
    "ExecutionAlreadyEndedError",
    "ExecutionAlreadyExistsError",
    "ExecutionBeamline",
    "ExecutionCannotBeClaimedError",
    "ExecutionCannotBeParkedError",
    "ExecutionNotFoundError",
    "ExecutionProcedureName",
    "ExecutionStatus",
    "ExecutionStep",
    "ExecutionStepAlreadyReportedError",
    "ExecutionStepCannotBeReportedError",
    "ExecutionStepNotFoundError",
    "ExecutionStepOutOfRangeError",
    "InvalidExecutionBeamlineError",
    "InvalidExecutionProcedureNameError",
    "InvalidExecutionStepsError",
    "InvalidStepReportError",
    "PinnedSetup",
    "SetupPin",
    "StepOutcome",
    "validated_steps",
]
