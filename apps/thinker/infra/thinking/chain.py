"""A thinking that answers a clean execution with a plan: collect, move, process.

The third profile, and the first whose proposal is longer than one run.
The ladder asks for the run it just read again with one value raised.
This one answers a clean execution at one beamline with three runs put
forward together: a scan there, the move of what the scan wrote to the
computing facility, and the processing of it there. When the question
about that plan's own execution comes back, it reads how each step ended
and what custody recorded against each, and stops.

Deterministic for the ladder's reason. What is being tested is the
machinery, here the plan route and a pursuit composing a plan into one
procedure, rather than anybody's judgement.

## The chain

```
    any step broken, or an engine that aborted or failed  ->  Refer
    the execution ended with steps it never reached       ->  Refer
    steps not reached and the execution still open        ->  Abstain
    the execution ran at another beamline                 ->  Abstain
    a step that did not finish                            ->  Refer
    its last run was a process, an objective given        ->  Stop
    its last run was a process, no objective              ->  Abstain
    not exactly one active operation under each name      ->  Refer
    otherwise                                             ->  Propose the plan
```

A step finished when it is done, or when its run was left going
somewhere else and the engine has since said it completed. That is the
reading a conductor makes before it walks on from such a step. A step
refused, skipped, or left going with no word since is referred rather
than read as an ending, because none of those is the plan having run.

## The plan

```
    collect  config smoke-19bm     at 19-bm    output runs/<id>/
    move     path runs/<id>/       from 19-bm  to alcf
    process  config tomocupy-19bm  at alcf     input runs/<id>/  output runs/<id>_rec/
```

The id is that of the execution the question was about. Every path is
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

An execution whose last run was a process. Which operation a step ran is
read off the record by name, retired ones included, because a step
walked before its operation was redefined cites the id it ran under.
That is the end of a chain whoever composed it, and nothing here tries
to tell this profile's plans from anybody else's.

Outcomes decide it, and datasets are only reported. Custody learns what
a process wrote by looking, about once a minute, while the question about
an execution is asked within moments of its closing, so what the process
wrote may not be listed yet when the answer is written. A rule that
waited for it would hold the pursuit on a race this side cannot win. So
the answer says whether custody lists the process's output and how many
datasets the steps produced, and stops either way.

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

from outcomes import COMPLETED, DONE, HANDED_OFF, ended_badly, faulted
from setups import CONFIG

from thinker.conclusions import Abstain, Propose, Refer, Run, Stop

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from thinker.case import Case, Step
    from thinker.conclusions import Conclusion
    from thinker.seams import Concluding, Gathering

RUN: Final = "run"
"""What the record calls a step that asks an engine to run something."""

BEAMLINE: Final = "19-bm"
"""The one beamline this chain is written for, as the record names it."""

HOME: Final = "19-bm"
"""The place at that beamline a scan writes to and a move leaves from."""

COMPUTE: Final = "alcf"
"""The place the scan is moved to and processed at."""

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

RUNS: Final = "runs"
"""The folder at each place every plan writes under."""

PROCESSED: Final = "_rec"
"""What the processed folder's name adds to the scan folder's."""

ACTIVE: Final = "Active"
"""The record's word for an operation a run may still cite."""

PLACE: Final = "place"
"""The scheme custody files an address at a place under, as place:path."""


@dataclass(frozen=True, slots=True)
class Chain:
    """Proposes a scan, its move and its processing, and stops once a process has run.

    Holds the gathering seam, because a case says neither where its
    execution ran nor which operations a plan's runs are written with.
    """

    gathering: Gathering

    def conclude(self, case: Case) -> Conclusion:
        """Say what should happen next, given what happened."""
        broken = [step for step in case.steps if faulted(step)]
        if broken:
            return Refer(
                said=(
                    f"{len(broken)} of {len(case.steps)} steps did not go well: "
                    f"{_listed(broken)}. Somebody should read the record before "
                    "anything more is put forward here."
                )
            )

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

        named = {name: self.gathering.operations(name) for name in (COLLECT, MOVE, PROCESS)}
        runs = [step for step in case.steps if step.asked.get("kind") == RUN]
        processes = {str(row.get("operation_id")) for row in named[PROCESS]}
        if runs and str(runs[-1].asked.get("operation_id")) in processes:
            return _ended(case, runs[-1])

        active = {name: _active(rows) for name, rows in named.items()}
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

        scanned, processed = _folders(case.execution_id)
        return Propose(
            runs=_plan({name: found[0] for name, found in active.items()}, case.execution_id),
            said=(
                f"Every step finished at {BEAMLINE}. Putting forward a scan there "
                f"into {scanned}, its move to {COMPUTE}, and its processing there "
                f"into {processed}, as one plan."
            ),
        )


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
    return f"{RUNS}/{observed}/", f"{RUNS}/{observed}{PROCESSED}/"


def _plan(operations: Mapping[str, str], observed: str) -> tuple[Run, ...]:
    """The three runs, in the order they are meant to run, every path placed now."""
    scanned, processed = _folders(observed)
    return (
        Run(operations[COLLECT], {CONFIG: COLLECTION, AT: HOME, OUTPUT: scanned}),
        Run(operations[MOVE], {PATH: scanned, FROM: HOME, TO: COMPUTE}),
        Run(
            operations[PROCESS],
            {CONFIG: PROCESSING, AT: COMPUTE, INPUT: scanned, OUTPUT: processed},
        ),
    )


def _ended(case: Case, process: Step) -> Conclusion:
    """The answer for an execution whose last run was a process and whose every step finished.

    Stop with an objective and Abstain without one, because a case given
    no objective has nothing for a stop to say was met.
    """
    produced = sum(len(step.produced) for step in case.steps)
    listed = _listing(process)
    if case.objective is None:
        return Abstain(
            said=(
                f"Every step finished and the last was a process. {listed} No "
                "objective was given, so there is nothing to say this met."
            )
        )
    return Stop(
        said=(
            f"Every step finished and the last was a process, which ends the chain. "
            f"{listed} The steps produced {produced} datasets between them."
        )
    )


def _listing(process: Step) -> str:
    """Whether custody lists what the process wrote, against the process, in words."""
    parameters = process.asked.get("parameters")
    if not isinstance(parameters, dict):
        return "The process carried no parameters, so what it wrote cannot be looked for."
    named = cast("Mapping[str, object]", parameters)
    at, output = named.get(AT), named.get(OUTPUT)
    if not isinstance(at, str) or not isinstance(output, str):
        return "The process names no place and folder it wrote, so neither can be looked for."
    held = f"{at}:{output}"
    found = any(
        address.scheme == PLACE and address.value == held
        for dataset in process.produced
        for address in dataset.addresses
    )
    if found:
        return f"Custody lists its output at {held}."
    return (
        f"Custody does not list its output at {held} yet, which may only mean "
        "it has not looked since the process finished."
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
