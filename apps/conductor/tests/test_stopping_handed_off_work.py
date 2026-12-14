"""Stopping work a step handed off, from the request in the record to the far side.

The record holds a request; a conductor reads it between two asks for
work, hands it to the engine that ran the step, and that engine asks its
far side. Each hop is a double here, and the checks are about who is
asked, how often, and what a refusal at each hop comes to.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest

from conductor.adapters.globus_move import GlobusMove, Item, Places
from conductor.adapters.globus_process import GlobusProcess
from conductor.adapters.globus_process import UnknownRoutineError as UnknownProcessError
from conductor.intake import serve
from conductor.repertoire import Repertoire
from conductor.seams import (
    Cancellation,
    NoAnswerError,
    RoutineNotRunHereError,
    Said,
    StopNotOfferedError,
    Stopping,
)
from tests._fakes import CollectingTasking, RecordingRunning

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

BEAMLINE = "19-bm"
PROCESS = "process"
MOVE = "move"


def _turns(count: int) -> Callable[[], bool]:
    remaining = iter(range(count))
    return lambda: next(remaining, None) is not None


def _cancel(execution_id: str = "e1", routine: str = PROCESS) -> Cancellation:
    return Cancellation(
        execution_id=execution_id, step_id="s2", routine=routine, reference="iri|r|1.pbs"
    )


@dataclass
class _Stopper:
    """A stopping seam that records what it was asked and fails as told."""

    fails: list[BaseException] = field(default_factory=list[BaseException])
    refuses: StopNotOfferedError | None = None
    asked: list[str] = field(default_factory=list[str])
    stopped: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    def stop(self, routine: str, reference: str) -> None:
        self.asked.append(reference)
        if self.refuses is not None:
            raise self.refuses
        if self.fails:
            raise self.fails.pop(0)
        self.stopped.append((routine, reference))


def _serve(
    keeper: CollectingTasking,
    stopper: Stopping | None,
    *,
    turns: int = 1,
    runs: frozenset[str] = frozenset({PROCESS}),
    said: list[str] | None = None,
    slept: list[float] | None = None,
) -> None:
    serve(
        keeper,
        BEAMLINE,
        running=RecordingRunning(),
        runs=runs,
        wait=7.0,
        backoff=3.0,
        stopping=stopper,
        keep_going=_turns(turns),
        pause=(slept if slept is not None else []).append,
        note=(said if said is not None else []).append,
    )


def test_a_request_to_stop_is_handed_to_the_engine_once_however_many_turns_see_it() -> None:
    keeper = CollectingTasking(cancels=[_cancel()])
    stopper = _Stopper()

    _serve(keeper, stopper, turns=3)

    assert stopper.stopped == [(PROCESS, "iri|r|1.pbs")]
    assert keeper.cancels_read == [BEAMLINE] * 3


def test_requests_are_read_before_the_turn_asks_for_work() -> None:
    order: list[str] = []

    @dataclass
    class _Keeper(CollectingTasking):
        def cancellations(self, beamline: str) -> list[Cancellation]:
            order.append("cancellations")
            return super().cancellations(beamline)

        def take(self, beamline: str, runs: frozenset[str], wait: float) -> None:
            order.append("take")

    _serve(_Keeper(), _Stopper())

    assert order == ["cancellations", "take"]


def test_a_request_for_a_routine_this_conductor_does_not_run_is_left_to_another() -> None:
    stopper = _Stopper()

    _serve(CollectingTasking(cancels=[_cancel(routine=MOVE)]), stopper, turns=2)

    assert stopper.stopped == []


def test_a_far_side_that_could_not_be_asked_is_asked_again_next_turn_after_a_backoff() -> None:
    stopper = _Stopper(fails=[NoAnswerError("the facility did not answer")])
    slept: list[float] = []

    _serve(CollectingTasking(cancels=[_cancel()]), stopper, turns=2, slept=slept)

    assert stopper.stopped == [(PROCESS, "iri|r|1.pbs")]
    assert slept == [3.0]


def test_an_engine_that_cannot_stop_work_is_said_once_and_not_asked_again() -> None:
    stopper = _Stopper(refuses=StopNotOfferedError(PROCESS, "no way to"))
    said: list[str] = []

    _serve(CollectingTasking(cancels=[_cancel()]), stopper, turns=3, said=said)

    refused = [line for line in said if "cannot be stopped" in line]
    assert len(refused) == 1
    assert refused[0].startswith("e1: ")
    assert stopper.asked == ["iri|r|1.pbs"]


def test_a_conductor_given_no_stopping_seam_never_reads_a_request() -> None:
    keeper = CollectingTasking(cancels=[_cancel()])

    _serve(keeper, None, turns=2)

    assert keeper.cancels_read == []


@dataclass
class _Engine:
    """An engine that runs and, when asked, stops."""

    stopped: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    def run(self, routine: str, parameters: Mapping[str, object], cites: object) -> object:
        raise AssertionError("nothing here runs a step")

    def stop(self, routine: str, reference: str) -> None:
        self.stopped.append((routine, reference))


def test_the_repertoire_hands_a_stop_to_the_engine_that_runs_its_routine() -> None:
    process, move = _Engine(), _Engine()
    repertoire = Repertoire.of((frozenset({PROCESS}), process), (frozenset({MOVE}), move))  # type: ignore[arg-type]

    repertoire.stop(MOVE, "task-1")

    assert (process.stopped, move.stopped) == ([], [(MOVE, "task-1")])


def test_the_repertoire_refuses_a_stop_for_an_engine_that_hands_nothing_off() -> None:
    repertoire = Repertoire.of((frozenset({PROCESS}), RecordingRunning()))

    with pytest.raises(StopNotOfferedError):
        repertoire.stop(PROCESS, "task-1")


def test_the_repertoire_refuses_a_stop_for_a_routine_it_does_not_run() -> None:
    repertoire = Repertoire.of((frozenset({PROCESS}), _Engine()))  # type: ignore[arg-type]

    with pytest.raises(RoutineNotRunHereError):
        repertoire.stop(MOVE, "task-1")


@dataclass
class _Computes:
    """A compute side that submits nothing here and may or may not cancel."""

    cancelled: list[str] = field(default_factory=list[str])

    def submit(self, **_: object) -> str:
        raise AssertionError("nothing here submits")

    def state(self, reference: str) -> Said:
        raise AssertionError("nothing here asks")


@dataclass
class _CancellingComputes(_Computes):
    def cancel(self, reference: str) -> None:
        self.cancelled.append(reference)


def _processor(computes: _Computes) -> GlobusProcess:
    return GlobusProcess(computes=computes, routines=frozenset({PROCESS}), places={"alcf": "/a"})


def test_a_process_engine_stops_work_through_a_compute_side_that_cancels() -> None:
    computes = _CancellingComputes()

    _processor(computes).stop(PROCESS, "iri|r|1.pbs")

    assert computes.cancelled == ["iri|r|1.pbs"]


def test_a_process_engine_whose_compute_side_cannot_cancel_refuses_the_stop() -> None:
    with pytest.raises(StopNotOfferedError):
        _processor(_Computes()).stop(PROCESS, "task-1")


def test_a_process_engine_refuses_a_stop_for_a_routine_it_was_not_told_about() -> None:
    computes = _CancellingComputes()

    with pytest.raises(UnknownProcessError):
        _processor(computes).stop(MOVE, "task-1")
    assert computes.cancelled == []


@dataclass
class _Transfers:
    cancelled: list[str] = field(default_factory=list[str])

    def submit(
        self, *, source: str, destination: str, items: Sequence[Item], label: str | None
    ) -> str:
        raise AssertionError("nothing here submits")

    def state(self, reference: str) -> Said:
        raise AssertionError("nothing here asks")


@dataclass
class _CancellingTransfers(_Transfers):
    def cancel(self, reference: str) -> None:
        self.cancelled.append(reference)


def _mover(transfers: _Transfers) -> GlobusMove:
    return GlobusMove(
        transfers=transfers,
        routines=frozenset({MOVE}),
        places=Places.parse("19-bm=c:/ alcf=a:/", "19-bm>alcf"),
    )


def test_a_move_engine_stops_work_through_a_transfer_side_that_cancels() -> None:
    transfers = _CancellingTransfers()

    _mover(transfers).stop(MOVE, "task-1")

    assert transfers.cancelled == ["task-1"]


def test_a_move_engine_whose_transfer_side_cannot_cancel_refuses_the_stop() -> None:
    with pytest.raises(StopNotOfferedError):
        _mover(_Transfers()).stop(MOVE, "task-1")


def test_a_move_engine_refuses_a_stop_for_a_routine_it_was_not_told_about() -> None:
    transfers = _CancellingTransfers()

    with pytest.raises(RoutineNotRunHereError):
        _mover(transfers).stop(PROCESS, "task-1")
    assert transfers.cancelled == []
