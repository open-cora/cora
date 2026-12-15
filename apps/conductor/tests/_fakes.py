"""Seams that keep what they were asked, so a walk can be checked.

None of them talks to anything. What a real control seam and a real
engine do to a beamline is out of scope here,
and nothing in this package's tests needs a beamline to check that a
procedure walked the way it was written.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from conductor.procedure import RECORD_PARAMETER, SET_ROUTINE, VALUE_PARAMETER
from conductor.repertoire import Repertoire
from conductor.seams import Citation, Ran, RoutineNotRunHereError, WorkHandedOffError

if TYPE_CHECKING:
    from conductor.outcomes import Outcome
    from conductor.seams import Assignment, Cancellation, Running

Asked = tuple[str, Mapping[str, object], "Citation | None"]
"""One request an engine received: the routine, its parameters, the keeper's ids.

A runtime alias rather than an annotation, because the factory below
builds a parametrised list from it and a name only the type checker can
see would not be there when it ran.
"""


@dataclass(slots=True)
class RecordingControl:
    """Remembers every move, and can be told to break on one of them.

    Runs the one routine the Channel Access adapter runs, and answers the
    way it does: the citation back unchanged, no engine reference, and a
    word of its own rather than an engine's, because no engine was asked.
    """

    moves: list[tuple[str, float]] = field(default_factory=list[tuple[str, float]])
    positions: dict[str, float] = field(default_factory=dict[str, float])
    breaks_on: str | None = None

    def run(self, routine: str, parameters: Mapping[str, object], cites: Citation | None) -> Ran:
        if routine != SET_ROUTINE:
            raise RoutineNotRunHereError(routine, f"this adapter runs only {SET_ROUTINE!r}")
        record = str(parameters[RECORD_PARAMETER])
        value = float(parameters[VALUE_PARAMETER])  # pyright: ignore[reportArgumentType]
        if self.breaks_on is not None and record == self.breaks_on:
            raise TimeoutError(f"{record} did not get there")
        self.moves.append((record, value))
        self.positions[record] = value
        return Ran(cites=cites, engine_reference=None, said="arrived")

    def read(self, record: str) -> float:
        return self.positions.get(record, 0.0)


def repertoire_of(control: Running, engine: Running) -> Repertoire:
    """The two fakes bound the way an entrypoint binds the real ones.

    Tests go through a `Repertoire` rather than past it, because routing
    by routine name is now part of how any step reaches any seam and a
    test that skipped it would exercise a path no deployment has.
    """
    return Repertoire.of(
        (frozenset({SET_ROUTINE}), control),
        (frozenset({"tomo_scan", "flyscan"}), engine),
    )


@dataclass(slots=True)
class RecordingRunning:
    """Remembers every routine it was asked for, with the ids it carried."""

    asked: list[Asked] = field(default_factory=list[Asked])
    says: str = "success"
    breaks_on: str | None = None
    answers_with: Citation | None = None
    """A citation to return instead of the one given, for the engine that drops them."""
    gives_no_reference: bool = False
    """For the engine whose routine opened no run and so named nothing."""
    declines: str | None = None
    """A routine this engine was never given, for the walk that must not call that a fault."""
    hands_off: str | None = None
    """A routine whose work outlives the bound, for the walk that must not call that done."""
    hands_off_as: str = "far-side-task-1"
    """What the far side called the work it took."""

    def run(self, routine: str, parameters: Mapping[str, object], cites: Citation | None) -> Ran:
        if self.declines is not None and routine == self.declines:
            raise RoutineNotRunHereError(routine, f"this engine was never given {routine!r}")
        if self.breaks_on is not None and routine == self.breaks_on:
            raise RuntimeError(f"the engine refused {routine}")
        if self.hands_off is not None and routine == self.hands_off:
            self.asked.append((routine, parameters, cites))
            raise WorkHandedOffError(routine=routine, reference=self.hands_off_as)
        self.asked.append((routine, parameters, cites))
        return Ran(
            cites=self.answers_with if self.answers_with is not None else cites,
            engine_reference=None if self.gives_no_reference else f"engine-uid-for-{routine}",
            said=self.says,
        )


class RecordingRefusedError(RuntimeError):
    """The reporting seam would not take a report."""


Stepped = tuple[int, "Outcome"]
"""One step report: the step's index, and how it ended.

Two values where it was three. The walk's reference went with
`walk_began`: a `Reporting` is bound to one execution before `conduct`
is given it, so nothing below that binding names a record.
"""


@dataclass(slots=True)
class CollectingRecording:
    """Keeps every report a walk made, and can refuse one of them.

    `order` holds nothing but method names, which is what the ordering
    checks read. `stepped` holds the arguments, so a test asserting
    content does not have to pick it out of a heterogeneous sequence.
    """

    stepped: list[Stepped] = field(default_factory=list[Stepped])
    ended: int = 0
    parked: int = 0
    order: list[str] = field(default_factory=list[str])
    refuses_step: int | None = None
    """A step index whose report raises, for the walk nothing can be told about."""

    def step_ended(self, index: int, outcome: Outcome) -> None:
        if self.refuses_step is not None and index == self.refuses_step:
            raise RecordingRefusedError(f"nothing could be told about step {index}")
        self.order.append("step_ended")
        self.stepped.append((index, outcome))

    def walk_ended(self) -> None:
        self.order.append("walk_ended")
        self.ended += 1

    def walk_parked(self) -> None:
        self.order.append("walk_parked")
        self.parked += 1


Reported = tuple[str, int, "Outcome"]
"""One step report as the whole seam sees it: the execution, the index, the outcome.

Three values where `Stepped` has two, because `Tasking` is not bound to an
execution and `Reporting` is. Which of the two a test uses says which
layer it is checking.
"""


@dataclass(frozen=True, slots=True)
class _BoundToCollector:
    """What this fake's claim hands back, bound to one execution.

    The same shape the HTTP adapter returns, so a test driving the loop
    exercises the binding rather than assuming it. Everything it records
    goes on the collector, which is what a test then reads.
    """

    collector: CollectingTasking
    execution_id: str

    def step_ended(self, index: int, outcome: Outcome) -> None:
        if self.collector.refuses_report is not None:
            raise self.collector.refuses_report
        self.collector.reported.append((self.execution_id, index, outcome))

    def walk_ended(self) -> None:
        self.collector.finished.append(self.execution_id)

    def walk_parked(self) -> None:
        self.collector.parked.append(self.execution_id)


@dataclass(slots=True)
class CollectingTasking:
    """A record that hands out prepared work and keeps everything it is told.

    `waiting` is answered in order and then exhausted, so a loop given two
    assignments and left running finds nothing on every turn after the
    second. That is what an idle beamline looks like and is the state a
    conductor spends almost all of its time in.

    `grants_claims` is the race, not a fault. A conductor that loses one
    is the ordinary outcome of two seeing one dispatch, and losing means
    getting nothing to report through.
    """

    waiting: list[Assignment] = field(default_factory=list["Assignment"])
    grants_claims: bool = True
    refuses_take: BaseException | None = None
    refuses_report: BaseException | None = None
    asked: list[tuple[str, frozenset[str], float]] = field(
        default_factory=list[tuple[str, frozenset[str], float]]
    )
    """Every ask, whole: the beamline, what the conductor runs, and the wait.

    One tuple rather than a list per argument, so a check about which
    routines went out cannot read them against the wrong ask.
    """
    claimed: list[str] = field(default_factory=list[str])
    reported: list[Reported] = field(default_factory=list[Reported])
    finished: list[str] = field(default_factory=list[str])
    parked: list[str] = field(default_factory=list[str])
    cancels: list[Cancellation] = field(default_factory=list["Cancellation"])
    """The requests to stop work this record holds, answered whole on every read."""
    cancels_read: list[str] = field(default_factory=list[str])

    def cancellations(self, beamline: str) -> list[Cancellation]:
        self.cancels_read.append(beamline)
        return list(self.cancels)

    def take(self, beamline: str, runs: frozenset[str], wait: float) -> Assignment | None:
        self.asked.append((beamline, runs, wait))
        if self.refuses_take is not None:
            raise self.refuses_take
        return self.waiting.pop(0) if self.waiting else None

    def claim(self, execution_id: str) -> _BoundToCollector | None:
        self.claimed.append(execution_id)
        if not self.grants_claims:
            return None
        return _BoundToCollector(collector=self, execution_id=execution_id)
