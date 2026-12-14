"""A thinking that answers a clean execution with a plan: collect, move, process, move back.

The third profile, and the first whose proposal is longer than one run.
The ladder asks for the run it just read again with one value raised.
This one answers a clean execution at one beamline with four runs put
forward together: a scan there, the move of what the scan wrote to the
computing facility, the processing of it there, and the move of what the
processing wrote back to the beamline. When the question
about that plan's own execution comes back, it reads how each step ended
and what custody recorded against each, and stops.

Deterministic for the ladder's reason. What is being tested is the
machinery, here the plan route and a pursuit composing a plan into one
procedure, rather than anybody's judgement.

## The chain

```
    a step broken, as a kind the pursuit can work around   ->  see below
    any other step broken, or an engine aborted or failed  ->  Refer
    the execution ended with steps it never reached       ->  Refer
    steps not reached and the execution still open        ->  Abstain
    the execution ran at another beamline                 ->  Abstain
    a step that did not finish                            ->  Refer
    it ended on a process or its move back, an objective  ->  Stop
    it ended on a process or its move back, no objective  ->  Abstain
    not exactly one active operation under each name      ->  Refer
    a pursuit asked and grants no compute place to use    ->  Refer
    otherwise                                             ->  Propose the plan
```

A step finished when it is done, or when its run was left going
somewhere else and the engine has since said it completed. That is the
reading a conductor makes before it walks on from such a step. A step
refused, skipped, or left going with no word since is referred rather
than read as an ending, because none of those is the plan having run.

## After a failure

A conductor names what kind of failure broke a step, and the pursuit that
asked says what else is allowed. Between them they decide what is tried,
and only the first broken step is read, because a walk stops there.

```
    no pursuit asked, or the cause names no kind    ->  Refer, as above
    access refused                                  ->  Refer, access-refused
    a third failure of one kind in this pursuit     ->  Refer, out-of-tries
    another beamline, or not one operation per name ->  Abstain, or Refer
    no granted compute place left untried           ->  Refer, place-unavailable
    beam lost                                       ->  Propose the plan again, beam-lost
    input unusable                                  ->  Propose the plan again
    a place unavailable, no scan taken yet          ->  Refer, place-unavailable
    the move back found its destination unavailable ->  Propose that move again
    a place unavailable                             ->  Propose the scan onward
```

The word after each is the answer's grounds. A compute place is tried in
the order the pursuit grants them, passing over every place this pursuit
has already found unavailable and every place other than the beamline's
that it does not also grant as a place to move data to. Processing at the
beamline's own place needs no move, because the scan is already there.

Input that could not be used is a scan to take again, into a fresh folder
named for the execution that failed. A place that was unavailable is not:
the scan that was taken is carried to the next place and processed there,
found through whichever step of the failed plan names its folder at the
beamline. Two tries per kind, then a person, with each execution's
failure listed in the answer.

A move back that found the beamline's place unavailable is tried alone
again, because what it carries has already been processed and is sitting
at the computing place. Such a failure is not counted against the
beamline's place as somewhere to process: processing there and receiving
a transfer there go through different machinery.

## The plan

```
    collect  config smoke-19bm               at 19-bm    output data/runs/<id>/
    move     path data/runs/<id>/            from 19-bm  to alcf
    process  config tomocupy-19bm            at alcf     input data/runs/<id>/
                                                         output analysis/runs/<id>_rec/
    move     path analysis/runs/<id>_rec/    from alcf   to 19-bm
```

That is the plan for a question no pursuit put, processed at alcf. A
pursuit says where it may process, so when one asked, the plan processes
at the first compute place it grants that it may also move data to, or
at the beamline's own place, which needs no move; alcf above stands for
whichever that is. A pursuit that grants no such place is referred
rather than answered with a place it did not grant. Which places a
deployment can process at is read from its host and written into the
pursuit by whoever starts it, never assumed here.

The id is that of the execution the question was about. The beamline's
place is rooted at the experiment's folder, which holds the scans in one
folder and the reconstructions in another, and the archive keeps them
that way, so the scan is written under the first and the processing under
the second. A move keeps a path the same at both ends, so the processing
writes at the computing place under the same name its result is to have
at home, and the move back carries it there. Processing at the beamline's
own place writes there directly and needs neither move. Every path is
placed before the first step runs, because the procedure a plan becomes
is fixed then and has nowhere to carry a value from one step to the
next: a run that reads what an earlier one wrote names that path itself.
The id makes the folder one nothing else has written into, and its name
says which execution the plan answered.

The processing is handed the scan's folder rather than a file in it. The
file's name is the detector's to choose and is not known before the scan
runs, so a folder is the only input a plan can name in advance. A
processing that takes only a file breaks on it, and the first rule
refers that.

## What ends it

An execution whose last run was a process, or a move to the beamline's
place of the folder a process in it wrote. Which operation a step ran is
read off the record by name, retired ones included, because a step
walked before its operation was redefined cites the id it ran under.
That is the end of a chain whoever composed it, and nothing here tries
to tell this profile's plans from anybody else's.

Outcomes decide it, and datasets are only reported. Custody learns what
a process wrote by looking, about once a minute, while the question about
an execution is asked within moments of its closing, so what the process
wrote may not be listed yet when the answer is written. A rule that
waited for it would hold the pursuit on a race this side cannot win. So
the answer says whether custody lists the process's output, and the
returned copy when there is one, and how many datasets the steps
produced, and stops either way.

## Why the names are spelled here

The beamline, the places, the operations, the setups and the parameter
names are literals, for the reason `outcomes` gives for its words, and a
check in the development tree that holds the facility's descriptors
compares each with the descriptor it copies. They are a commissioning
fact about one beamline rather than anything a thinker knows, so a
second beamline is a second file behind its own dotted path rather than
a setting here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, cast

from kinds import (
    ACCESS_REFUSED,
    BEAM_LOST,
    INPUT_UNUSABLE,
    OUT_OF_TRIES,
    PLACE_UNAVAILABLE,
    TRIES,
    first_failure,
    kind_of,
    observed,
    tries,
)
from outcomes import COMPLETED, DONE, HANDED_OFF, ended_badly, faulted
from setups import CONFIG

from thinker.conclusions import Abstain, Propose, Refer, Run, Stop

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from thinker.case import Case, Step
    from thinker.conclusions import Conclusion
    from thinker.pursuit import Pursuit
    from thinker.seams import Concluding, Gathering

RUN: Final = "run"
"""What the record calls a step that asks an engine to run something."""

BEAMLINE: Final = "19-bm"
"""The one beamline this chain is written for, as the record names it."""

HOME: Final = "19-bm"
"""The place at that beamline a scan writes to and a move leaves from."""

COMPUTE: Final = "alcf"
"""The place a scan is moved to and processed at when no pursuit asked."""

COLLECT: Final = "collect"
MOVE: Final = "move"
PROCESS: Final = "process"

COLLECTION: Final = "smoke-19bm"
"""The setup the scan names."""

PROCESSING: Final = "tomocupy-19bm"
"""The setup the processing names."""

AT: Final = "at"
OUTPUT: Final = "output"
INPUT: Final = "input"
PATH: Final = "path"
FROM: Final = "from"
TO: Final = "to"

SCANS: Final = "data/runs"
"""The folder, under each place's root, a plan's scans are written under."""

RESULTS: Final = "analysis/runs"
"""The folder, under each place's root, a plan's processing writes under."""

PROCESSED: Final = "_rec"
"""What the processed folder's name adds to the scan folder's."""

ACTIVE: Final = "Active"
"""The record's word for an operation a run may still cite."""

PLACE: Final = "place"
"""The scheme custody files an address at a place under, as place:path."""


@dataclass(frozen=True, slots=True)
class Chain:
    """Proposes a scan, its move, its processing and the move back, and stops once it has run.

    Holds the gathering seam, because a case says neither where its
    execution ran nor which operations a plan's runs are written with.
    """

    gathering: Gathering

    def conclude(self, case: Case) -> Conclusion:
        """Say what should happen next, given what happened."""
        broken = [step for step in case.steps if faulted(step)]
        if broken:
            return self._after_failure(case, broken)

        unreached = case.unreached()
        if unreached and case.ended:
            return Refer(
                said=(
                    f"The execution was closed with {len(unreached)} of "
                    f"{len(case.steps)} steps never reached, and nothing here says "
                    "why. Somebody should read the record."
                )
            )
        if unreached:
            return Abstain(
                said=(
                    f"{len(unreached)} of {len(case.steps)} steps have not reported "
                    "and the execution is still open, so there is nothing to answer "
                    "yet."
                )
            )

        beamline = self.gathering.execution(case.execution_id).get("beamline")
        if beamline != BEAMLINE:
            return Abstain(
                said=(
                    f"The execution ran at {beamline!r}, and this chain is written "
                    f"for the places at {BEAMLINE}, so there is nothing here it can "
                    "propose."
                )
            )

        unfinished = [step for step in case.steps if not _finished(step)]
        if unfinished:
            return Refer(
                said=(
                    f"{len(unfinished)} of {len(case.steps)} steps ended without "
                    f"finishing: {_listed(unfinished)}. Somebody should read the "
                    "record before anything more is put forward here."
                )
            )

        runs = [step for step in case.steps if step.asked.get("kind") == RUN]
        processes = {str(row.get("operation_id")) for row in self.gathering.operations(PROCESS)}
        ran = [step for step in runs if str(step.asked.get("operation_id")) in processes]
        if ran and runs[-1] is ran[-1]:
            return _ended(case, ran[-1], None)
        if ran and _returns(runs[-1], ran[-1]):
            return _ended(case, ran[-1], runs[-1])

        operations = self._operations()
        if isinstance(operations, Refer):
            return operations

        place = COMPUTE if case.pursuit is None else _alternative(case.pursuit, set())
        if place is None:
            granted = ", ".join(case.pursuit.compute_places) if case.pursuit else ""
            return Refer(
                said=(
                    f"Every step finished at {BEAMLINE}, and the pursuit grants no compute "
                    "place a scan could be processed at, the beamline's own or one it may "
                    f"also move data to: {granted or 'none at all'}."
                )
            )
        scanned, processed = _folders(case.execution_id)
        if place == HOME:
            carried = f"its processing where it was taken into {processed}"
        else:
            carried = (
                f"its move to {place}, its processing there into {processed}, "
                "and the move of that back"
            )
        return Propose(
            runs=_plan(operations, case.execution_id, place),
            said=(
                f"Every step finished at {BEAMLINE}. Putting forward a scan there "
                f"into {scanned}, {carried}, as one plan."
            ),
        )

    def _after_failure(self, case: Case, broken: Sequence[Step]) -> Conclusion:
        """Try what the pursuit grants for the failure's kind, or refer.

        Only the first broken step is read for a kind, because the walk
        stops at the first failure and anything broken after it was
        reported by an engine, which names no kind.
        """
        failed = broken[0]
        kind = kind_of(failed)
        if case.pursuit is None or kind is None:
            return _referred(case, broken)
        if kind == ACCESS_REFUSED:
            return Refer(
                said=(
                    f"Step {failed.index} was refused access{_at(failed)}, which only a "
                    "person can grant. Nothing more is put forward until somebody does."
                ),
                grounds=ACCESS_REFUSED,
            )
        tried = tries(case, kind)
        if tried > TRIES:
            return Refer(
                said=(
                    f"Step {failed.index} failed as {kind} for the {_nth(tried)} time in "
                    f"this pursuit, past the {TRIES} tries this profile makes for one "
                    f"kind. {_history(case)}"
                ),
                grounds=OUT_OF_TRIES,
            )

        beamline = self.gathering.execution(case.execution_id).get("beamline")
        if beamline != BEAMLINE or case.pursuit.beamline != BEAMLINE:
            return Abstain(
                said=(
                    f"The execution ran at {beamline!r} for a pursuit at "
                    f"{case.pursuit.beamline!r}, and this chain is written for the "
                    f"places at {BEAMLINE}, so there is nothing here it can try."
                )
            )
        operations = self._operations()
        if isinstance(operations, Refer):
            return operations

        if kind == PLACE_UNAVAILABLE and _homeward(failed):
            return Propose(
                runs=(Run(operations[MOVE], dict(_parameters(failed))),),
                said=(
                    f"Step {failed.index} could not carry what was processed back to "
                    f"{HOME}. It is already processed, so only the move is tried "
                    f"again. This is try {tried} of {TRIES} for {kind}."
                ),
                grounds=PLACE_UNAVAILABLE,
            )

        place = _alternative(case.pursuit, _failed_places(case))
        if place is None:
            return Refer(
                said=(
                    f"Step {failed.index} failed as {kind}, and the pursuit grants no "
                    "compute place that has not already been unavailable to it: "
                    f"{', '.join(case.pursuit.compute_places) or 'none at all'}."
                ),
                grounds=PLACE_UNAVAILABLE,
            )

        if kind == BEAM_LOST:
            scanned, processed = _folders(case.execution_id)
            return Propose(
                runs=_plan(operations, case.execution_id, place),
                said=(
                    f"Step {failed.index} lost beam{_at(failed)}, so its scan holds no "
                    f"data worth processing. The scan is taken again at {BEAMLINE} into "
                    f"{scanned} once there is beam and processed at {place} into "
                    f"{processed}. This is try {tried} of {TRIES} for {kind}."
                ),
                grounds=BEAM_LOST,
            )

        if kind == INPUT_UNUSABLE:
            scanned, processed = _folders(case.execution_id)
            return Propose(
                runs=_plan(operations, case.execution_id, place),
                said=(
                    f"Step {failed.index} could not use what it was handed, so the scan "
                    f"is taken again at {BEAMLINE} into {scanned} and processed at "
                    f"{place} into {processed}. This is try {tried} of {TRIES} for "
                    f"{kind}."
                ),
                grounds=INPUT_UNUSABLE,
            )

        scanned = _scanned(case)
        if scanned is None:
            return Refer(
                said=(
                    f"Step {failed.index} found{_at(failed)} unavailable before any scan "
                    f"was taken at {BEAMLINE}, and a scan has no other place to be taken."
                ),
                grounds=PLACE_UNAVAILABLE,
            )
        processed = _folders(case.execution_id)[1]
        return Propose(
            runs=_onward(operations, scanned, processed, place),
            said=(
                f"Step {failed.index} found{_at(failed)} unavailable. The scan in "
                f"{scanned} is processed at {place} instead, into {processed}, "
                f"without scanning again. This is try {tried} of {TRIES} for {kind}."
            ),
            grounds=PLACE_UNAVAILABLE,
        )

    def _operations(self) -> dict[str, str] | Refer:
        """The one active operation under each name a plan needs, or the refusal to guess."""
        active = {
            name: _active(self.gathering.operations(name)) for name in (COLLECT, MOVE, PROCESS)
        }
        unclear = {name: found for name, found in active.items() if len(found) != 1}
        if unclear:
            counted = ", ".join(f"{name} has {len(found)}" for name, found in unclear.items())
            return Refer(
                said=(
                    "The record does not hold exactly one active operation under "
                    f"each name this plan needs: {counted}. Which one a run means "
                    "is not this profile's to guess."
                )
            )
        return {name: found[0] for name, found in active.items()}


def _referred(case: Case, broken: Sequence[Step]) -> Refer:
    """The answer for a failure nothing here knows what to try for."""
    return Refer(
        said=(
            f"{len(broken)} of {len(case.steps)} steps did not go well: "
            f"{_listed(broken)}. Somebody should read the record before "
            "anything more is put forward here."
        )
    )


def _failed_places(case: Case) -> set[str]:
    """Every place this pursuit has found unavailable, this execution included."""
    found: set[str] = set()
    for seen in observed(case):
        failed = first_failure(seen)
        if failed is not None and kind_of(failed) == PLACE_UNAVAILABLE and not _homeward(failed):
            place = _place(failed)
            if place is not None:
                found.add(place)
    return found


def _alternative(pursuit: Pursuit, failed: set[str]) -> str | None:
    """The first compute place the pursuit grants that has not been unavailable.

    In the pursuit's own order, which is the order whoever started it
    named them in. A place other than the beamline's needs the scan moved
    there, so it has to be granted as a place to move to as well.
    """
    for place in pursuit.compute_places:
        if place in failed:
            continue
        if place != HOME and place not in pursuit.places:
            continue
        return place
    return None


def _parameters(step: Step) -> Mapping[str, object]:
    """A run's parameters, or nothing for a step that is not a run."""
    parameters = step.asked.get("parameters")
    if not isinstance(parameters, dict):
        return {}
    return cast("Mapping[str, object]", parameters)


def _place(step: Step) -> str | None:
    """The place a run reached for: where a move went, or where anything else ran."""
    parameters = _parameters(step)
    reached = parameters.get(TO) if TO in parameters else parameters.get(AT)
    return reached if isinstance(reached, str) else None


def _homeward(step: Step) -> bool:
    """Whether a step is a move to the beamline's place, which only a move back is."""
    parameters = _parameters(step)
    return parameters.get(TO) == HOME and FROM in parameters


def _returns(last: Step, process: Step) -> bool:
    """Whether the last run carried what a process wrote back to the beamline's place."""
    return _homeward(last) and _parameters(last).get(PATH) == _parameters(process).get(OUTPUT)


def _at(step: Step) -> str:
    """Where a step reached, as a phrase for a `said`, or nothing if it named nowhere."""
    place = _place(step)
    return "" if place is None else f" at {place}"


def _scanned(case: Case) -> str | None:
    """The folder at the beamline's place a scan in this execution wrote, if any step names one.

    A collect names it as its output, a move from the beamline as its
    path, and a process at the beamline as its input. A plan put forward
    after a place was unavailable has no collect, so the second and third
    are how a later try finds the scan the first one took. A collect that
    did not finish took no scan, and then there is none.
    """
    for step in case.steps:
        parameters = _parameters(step)
        if parameters.get(AT) == HOME and OUTPUT in parameters and INPUT not in parameters:
            if not _finished(step):
                return None
            found = parameters.get(OUTPUT)
        elif parameters.get(FROM) == HOME:
            found = parameters.get(PATH)
        elif parameters.get(AT) == HOME and INPUT in parameters:
            found = parameters.get(INPUT)
        else:
            continue
        if isinstance(found, str):
            return found
    return None


def _nth(count: int) -> str:
    """A count as an ordinal word, for a `said`."""
    return {1: "first", 2: "second", 3: "third"}.get(count, f"{count}th")


def _history(case: Case) -> str:
    """What the pursuit's executions failed as, in order, for a person picking it up."""
    failures = [
        f"{seen.execution_id} {kind_of(failed) or 'unclassified'}{_at(failed)}"
        for seen in observed(case)
        if (failed := first_failure(seen)) is not None
    ]
    return "Failures so far: " + "; ".join(failures) + "."


def _finished(step: Step) -> bool:
    """Whether a step is done, or was left going somewhere else and has since completed."""
    became = step.became
    if became is None:
        return False
    if became.reported == DONE:
        return True
    return became.reported == HANDED_OFF and became.engine_state == COMPLETED


def _active(rows: Sequence[Mapping[str, object]]) -> list[str]:
    """The ids of the operations among these that a run may still cite."""
    return [str(row.get("operation_id")) for row in rows if row.get("status") == ACTIVE]


def _folders(observed: str) -> tuple[str, str]:
    """Where the scan writes and where its processing writes, named for the execution."""
    return f"{SCANS}/{observed}/", f"{RESULTS}/{observed}{PROCESSED}/"


def _plan(operations: Mapping[str, str], observed: str, compute: str) -> tuple[Run, ...]:
    """A scan and what carries it to processing, in order, every path placed now."""
    scanned, processed = _folders(observed)
    return (
        Run(operations[COLLECT], {CONFIG: COLLECTION, AT: HOME, OUTPUT: scanned}),
        *_onward(operations, scanned, processed, compute),
    )


def _onward(
    operations: Mapping[str, str], scanned: str, processed: str, compute: str
) -> tuple[Run, ...]:
    """The scan's move to where it is processed, the processing there, and the move back.

    No move either way when it is processed at the beamline's own place,
    because the scan is already there and so is what processing it writes.
    """
    process = Run(
        operations[PROCESS],
        {CONFIG: PROCESSING, AT: compute, INPUT: scanned, OUTPUT: processed},
    )
    if compute == HOME:
        return (process,)
    return (
        Run(operations[MOVE], {PATH: scanned, FROM: HOME, TO: compute}),
        process,
        Run(operations[MOVE], {PATH: processed, FROM: compute, TO: HOME}),
    )


def _ended(case: Case, process: Step, returned: Step | None) -> Conclusion:
    """The answer for an execution that ended on a process or its move back, every step finished.

    Stop with an objective and Abstain without one, because a case given
    no objective has nothing for a stop to say was met.
    """
    produced = sum(len(step.produced) for step in case.steps)
    last = "a process" if returned is None else "the move back of what a process wrote"
    listed = _listing(process, AT, OUTPUT, "its output")
    if returned is not None:
        listed += " " + _listing(returned, TO, PATH, "the copy carried home")
    if case.objective is None:
        return Abstain(
            said=(
                f"Every step finished and the last was {last}. {listed} No "
                "objective was given, so there is nothing to say this met."
            )
        )
    return Stop(
        said=(
            f"Every step finished and the last was {last}, which ends the chain. "
            f"{listed} The steps produced {produced} datasets between them."
        )
    )


def _listing(step: Step, place: str, folder: str, what: str) -> str:
    """Whether custody lists, against a step, what it left at the place and folder it names."""
    parameters = step.asked.get("parameters")
    if not isinstance(parameters, dict):
        return f"Step {step.index} carried no parameters, so {what} cannot be looked for."
    named = cast("Mapping[str, object]", parameters)
    at, output = named.get(place), named.get(folder)
    if not isinstance(at, str) or not isinstance(output, str):
        return f"Step {step.index} names no place and folder, so {what} cannot be looked for."
    held = f"{at}:{output}"
    found = any(
        address.scheme == PLACE and address.value == held
        for dataset in step.produced
        for address in dataset.addresses
    )
    if found:
        return f"Custody lists {what} at {held}."
    return (
        f"Custody does not list {what} at {held} yet, which may only mean "
        "it has not looked since the step finished."
    )


def _listed(steps: Sequence[Step]) -> str:
    """The steps by index and the word each ended on, for a `said`."""
    return ", ".join(f"step {step.index} {ended_badly(step)}" for step in steps)


def inference(gathering: Gathering) -> Concluding:
    """Hand back the thinking, which is what the profile setting calls.

    `gathering` is kept rather than ignored, which is what separates this
    profile from the ladder: where an execution ran and which operation
    answers to each name are the record's, and a case carries neither.

    Annotated with the Protocol rather than with the class, so a type
    checker reads this file as a claim that the class satisfies the seam
    and fails here if it stops doing so.
    """
    return Chain(gathering=gathering)
