"""Walk a procedure, holding each step's claim for exactly as long as it runs.

The walk is sequential and stops at the first step that does not finish.
Both of those are decisions rather than defaults.

**Sequential**, because a conductor that interleaved steps would be the
thing creating the hazard it exists to prevent, and nothing has asked for
parallelism. When something does, the ledger is already the mechanism: two
steps may run at once exactly when their claims do not overlap.

**Stops**, because a step that was refused, that broke, or whose work
is still running somewhere leaves the beamline in a state this system
did not plan for, and the next step was written on the assumption that
the one before it finished. Carrying on would be guessing. The steps not
reached are reported as `Skipped` rather than omitted, so a reader of the
tally can see the whole procedure and where it stopped.

## Stopping is not always ending

A step whose work is still running elsewhere stops the walk for the same
reason a break does, and differs in one way that matters: the work may
yet finish, and when it does the steps after it are exactly the ones
that should run. So the walk parks rather than ends. It reports the
handed-off step, says it parked, and leaves the steps after it
unreported, because nothing has reached them and skipping them would
claim the walk is over.

The record takes it from there. Whatever watches the far side reports
the work ending, the keeper offers the execution again, and a walk takes
it back from the step after, or, if the work did not complete, reports
the rest skipped and ends, which is the record a walk left before
parking existed. Nothing here waits, and nothing is held while it is
parked: a claim lasts as long as its step's call, handoff included.

## What a walk reports as it goes

Outcomes reach the recording seam one at a time, as each step ends,
rather than in the tally at the bottom. The tally is built on the last
line, so a process that dies before reaching it leaves nothing at all,
not even the steps that finished. Reporting on the way through is what
makes those steps survive the walk.

Every outcome goes out, `Skipped` included. Whether a run of skips is
worth a call each is a question about a particular way of recording,
and answering it here would put one deployment's cost model in the
loop that every deployment shares.

## What a walk does not do

It does not stop the hardware when it ends. Kill a driver mid-move and
the motor travels to its target with nothing alive that asked for it, and
a SIGKILL offers no hook at all.
So a conductor cannot promise that dying stops anything, and this module
does not pretend to: anything that must stop on abandonment needs a
watchdog beside the hardware, which is neither this nor the keeper. What
reporting buys is narrower and worth stating exactly: the record of a
walk can survive the walk. The walk cannot.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from conductor.claims import ClaimConflictError, Ledger
from conductor.outcomes import Broke, Declined, Done, HandedOff, Outcome, Refused, Skipped
from conductor.repertoire import Stationing
from conductor.seams import (
    ReferenceNotCarriedError,
    RoutineNotRunHereError,
    WorkHandedOffError,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from conductor.procedure import Procedure, Step
    from conductor.seams import Citation, Reporting, Running


@dataclass(frozen=True, slots=True)
class Walk:
    """What one pass over a procedure came to.

    It has no name of its own. It had one, minted at the top of the walk
    and carried into each engine's record, and that existed because
    nothing else identified the work: a walk opened its own record, so
    the only identity available was one it made up. The keeper dispatches an
    execution now, and the id of that execution is what everything
    reporting on this walk already uses. A second name beside it would be
    one nothing else in the system knows.

    A caller wanting to know where a walk got to after the process
    holding this has gone asks the keeper for the execution, which is where
    every outcome went as it happened.
    """

    procedure: str
    outcomes: Sequence[Outcome]
    parked: bool = False
    """Whether the walk stopped at work still running elsewhere and will be taken back.

    The outcomes then end at the handed-off step, because the steps after
    it were not reached and are not skipped.
    """

    @property
    def finished(self) -> bool:
        """Whether every step this walk reached ran without being refused or breaking.

        Of this walk and not of the execution. A walk that takes a parked
        execution back reaches only the steps after the ones already
        reported, and a parked walk is never finished, because its last
        step is still running.
        """
        return all(isinstance(outcome, Done) for outcome in self.outcomes)

    def tally(self) -> dict[str, int]:
        """How many of each outcome, for printing at the end of a session.

        The key is absent rather than zero when there is nothing to say,
        so a tally names only what happened.
        """
        counted: dict[str, int] = {}
        for outcome in self.outcomes:
            name = type(outcome).__name__
            counted[name] = counted.get(name, 0) + 1
        return counted


class _RecordsNothing:
    """What a walk reports through when its caller named nowhere.

    A walk with this one promises nothing about surviving itself, which
    is the right promise for a procedure somebody is watching run from a
    terminal. It is an object rather than two `if` statements so that
    the loop below reads the same either way.

    It had a third method once. `walk_began` went when the keeper started
    composing the work: a walk no longer opens its record, it is handed
    one that already exists.
    """

    def step_ended(self, index: int, outcome: Outcome) -> None:
        """Say nothing."""

    def walk_ended(self) -> None:
        """Say nothing."""

    def walk_parked(self) -> None:
        """Say nothing, and leave nothing to take the walk back.

        A walk run from a terminal that parks has stopped at work still
        running elsewhere, and that is where it ends: there is no record
        to offer it again once the work stops.
        """


def conduct(
    procedure: Procedure,
    *,
    running: Running,
    ledger: Ledger | None = None,
    reporting: Reporting | None = None,
    cites: Sequence[Citation] | None = None,
    start: int = 0,
    stopped: bool = False,
) -> Walk:
    """Walk a procedure across the seams, one claim at a time, reporting as it goes.

    `ledger` is taken rather than made so that two walks in one process
    share one, which is what makes a claim mean anything between them. A
    walk given none gets its own, which is right for a single procedure
    and wrong the moment there are two.

    `reporting` is where each outcome goes as it happens, bound to the
    execution the keeper dispatched. A walk given none still returns
    everything it did; it just leaves nothing behind if it does not get
    to the end, which is the right shape for a procedure somebody is
    running from a terminal.

    It does not announce itself before the first step. It used to, and
    the three things it announced are all things the keeper writes before
    anything is asked to drive them.

    `cites` is the keeper's ids for these steps, one per step and in their
    order, which each run carries into the engine's own record.
    A walk given none writes no keeper keys, which is what a procedure run
    from a terminal should do: whatever watches that engine then sees a run
    somebody started by hand, because that is what it was.

    A `cites` of the wrong length is refused rather than zipped to the
    shorter of the two. The failure it would otherwise cause is a run
    filed against the wrong step of the right execution, which reads as
    a plausible record and is detectable by nobody.

    Nothing here records where a run's data went. An engine's own name
    for a run comes back on `Ran` and goes no further, because reading
    it needs no driving and a reporter watching that engine reads it
    from the same place: see `seams` for why the seam that did this was
    taken out rather than kept for the engines that made it easy.

    `start` and `stopped` are how a parked walk is taken back. `start` is
    the first step this walk reaches, and the steps before it are neither
    driven nor reported again, because an earlier walk of the same
    execution already reported them. `stopped` begins the walk already
    stopped, so every step from `start` on is reported skipped and the
    walk ends: what a walk does when the work it handed off did not
    complete. A `start` outside the procedure is refused rather than
    clamped, for the reason a short `cites` is.

    A step handed off parks the walk: it is reported, then `walk_parked`
    is sent in place of `walk_ended`, and the steps after it are not
    reported at all. The module docstring says why.
    """
    if cites is not None and len(cites) != len(procedure.steps):
        raise ValueError(
            f"the procedure {procedure.name!r} has {len(procedure.steps)} steps and was "
            f"given {len(cites)} citations, so nothing could say which step is which"
        )
    if not 0 <= start <= len(procedure.steps):
        raise ValueError(
            f"the procedure {procedure.name!r} has {len(procedure.steps)} steps, so a walk "
            f"cannot start at step {start}"
        )

    book = ledger if ledger is not None else Ledger()
    told: Reporting = reporting if reporting is not None else _RecordsNothing()

    described = [step.describes for step in procedure.steps]

    outcomes: list[Outcome] = []

    for index in range(start, len(procedure.steps)):
        if stopped:
            outcome: Outcome = Skipped(step=described[index])
        else:
            outcome = _attempt(
                procedure.steps[index],
                described=described[index],
                holder=f"{procedure.name}[{index}]",
                book=book,
                running=running,
                cites=None if cites is None else cites[index],
            )
            stopped = not isinstance(outcome, Done)

        outcomes.append(outcome)
        told.step_ended(index, outcome)

        if isinstance(outcome, HandedOff):
            told.walk_parked()
            return Walk(procedure=procedure.name, outcomes=tuple(outcomes), parked=True)

    told.walk_ended()
    return Walk(procedure=procedure.name, outcomes=tuple(outcomes))


def _attempt(
    step: Step,
    *,
    described: str,
    holder: str,
    book: Ledger,
    running: Running,
    cites: Citation | None,
) -> Outcome:
    """Run one step under its claim and turn whatever happened into a word.

    Split out of the loop so that reporting an outcome sits outside it.
    A recording seam that raised inside this `except Exception` would be
    recorded as the step having broken, which is a lie about the step:
    the move arrived and only the telling failed.

    `RoutineNotRunHereError` is caught above it for a related reason. An
    engine asked for something it was never given has not broken, and
    the arm below cannot see the difference, so without this one a
    beamline that simply does not do a thing reports a fault and
    whatever reads faults goes looking for a person.

    `WorkHandedOffError` is caught apart for the same reason as the
    one above it. A seam that waited out its bound has not failed and
    the work has not finished, so neither `Done` nor `Broke` is true of
    it, and the arm below would call it a fault.

    `ReferenceNotCarriedError` is deliberately not caught apart. An
    engine that dropped the ids it was handed did break, and the arm
    below is where it belongs.

    The station check runs before the claim is taken and outside the
    block entirely, because nothing has gone wrong when it fires. It is
    a step this deployment will not run, which is what `Declined`
    already means, and putting it inside would dress a disagreement
    about configuration up as an engine fault.
    """
    stray = _claimed_off_station(step, running)
    if stray:
        drives = running.station_for(step.routine) if isinstance(running, Stationing) else None
        return Declined(
            step=described,
            routine=step.routine,
            cause=(
                f"this step claims {list(stray)}, outside the station the engine for "
                f"{step.routine!r} drives, {list(drives or ())}. A claim is a ledger lock "
                "rather than a fence, so running it would lock names outside the station "
                "and drive the station"
            ),
        )

    try:
        with book.granted(holder, step.claim):
            ran = running.run(step.routine, step.parameters, cites)
            if ran.cites != cites:
                raise ReferenceNotCarriedError(routine=step.routine, asked=cites, got=ran.cites)
            return Done(step=described, ran=ran)
    except ClaimConflictError as conflict:
        return Refused(step=described, holder=conflict.holder, overlap=conflict.overlap)
    except RoutineNotRunHereError as declined:
        return Declined(
            step=described,
            routine=declined.routine,
            cause=f"{type(declined).__name__}: {declined}",
        )
    except WorkHandedOffError as running_still:
        return HandedOff(step=described, reference=running_still.reference)
    except Exception as exc:
        return Broke(step=described, cause=f"{type(exc).__name__}: {exc}")


def _claimed_off_station(step: Step, running: Running) -> tuple[str, ...]:
    """Scopes this step claims that no namespace of the engine's station covers.

    Empty whenever there is nothing to compare, which is the ordinary
    case twice over: a step that drives no device claims nothing, and an
    engine whose work happens at another facility has no station to be
    compared against.

    What this catches is a procedure and a deployment written apart and
    since drifted. Measured at this facility: a conductor was repointed
    from its simulator to the station, and the confirmed procedure,
    which could not then be retired, went on claiming the simulator. Nothing
    refused it. It took a lock on a namespace nobody was serving,
    scanned the station, and reported success, and the only thing that
    ever said so was a checker somebody had to run by hand.

    A station is several namespaces and a scope has to sit inside one of
    them. With only the one read off the prefix, every honest claim on a
    motor served under another name is declined as if it were that
    drift. A deployment names the rest beside its server's own, and the
    configuration refuses a list that leaves the server's out, so a
    repointed prefix still cannot leave its station behind.
    """
    if not isinstance(running, Stationing):
        return ()
    station = running.station_for(step.routine)
    if station is None:
        return ()
    return tuple(
        str(scope)
        for scope in sorted(step.claim.scopes, key=str)
        if not any(str(scope).startswith(namespace) for namespace in station)
    )
