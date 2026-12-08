"""What a move or a process does when the far side cannot be asked about work it accepted.

Both engines wait on accepted work in a loop of their own, written out
twice because adapters do not import each other, so every case below runs
against both and the two copies cannot drift apart unnoticed.

A question that fails on the way says nothing about the work. The work
has a reference and may still be going, so breaking the step would lose
the reference while the work went on, and whatever repaired the step
would start it a second time.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from conductor.adapters import globus_move, globus_process
from conductor.adapters.globus_move import SUCCEEDED, GlobusMove, Places
from conductor.adapters.globus_process import GlobusProcess, places_from
from conductor.seams import NoAnswerError, Ran, Said, WorkHandedOffError

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

SILENCE = NoAnswerError("the far side could not be asked")
"""A question that failed on the way, as a profile raises it."""


@dataclass
class _FarSide:
    """A service of either kind: it takes any work and answers from a script.

    The last answer repeats once the script runs out, so a script of one
    answer is a far side that always says the same thing.
    """

    answers: list[Said | NoAnswerError]
    asked: int = 0

    def submit(self, **_: object) -> str:
        return "task-1"

    def state(self, reference: str) -> Said:
        self.asked += 1
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, NoAnswerError):
            raise answer
        return answer


def _move(far: _FarSide, timeout: float, poll: float) -> Callable[[], Ran]:
    engine = GlobusMove(
        transfers=far,
        routines=frozenset({"move"}),
        places=Places.parse("here=c1:/ there=c2:/", "here>there"),
        settle_timeout=timeout,
        poll_interval=poll,
    )
    return lambda: engine.run("move", {"path": "scan.h5", "from": "here", "to": "there"}, None)


def _process(far: _FarSide, timeout: float, poll: float) -> Callable[[], Ran]:
    engine = GlobusProcess(
        computes=far,
        routines=frozenset({"process"}),
        places=places_from("here=/srv/here"),
        configs={"recon": {"rotation-axis": 1024.0}},
        settle_timeout=timeout,
        poll_interval=poll,
    )
    step = {"config": "recon", "at": "here", "input": "scan.h5", "output": "recon/"}
    return lambda: engine.run("process", step, None)


ENGINES = pytest.mark.parametrize(
    ("build", "module"),
    [(_move, globus_move), (_process, globus_process)],
    ids=["move", "process"],
)


@ENGINES
def test_a_question_left_unanswered_is_asked_again_and_the_run_still_finishes(
    build: Callable[[_FarSide, float, float], Callable[[], Ran]], module: ModuleType
) -> None:
    far = _FarSide([SILENCE, SILENCE, Said(SUCCEEDED)])

    ran = build(far, 5.0, 0.0)()

    assert ran.said == SUCCEEDED
    assert far.asked == 3


@ENGINES
def test_each_unanswered_question_doubles_the_wait_and_an_answer_puts_it_back(
    build: Callable[[_FarSide, float, float], Callable[[], Ran]],
    module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waits: list[float] = []
    monkeypatch.setattr(module.time, "sleep", waits.append)
    far = _FarSide([SILENCE, SILENCE, SILENCE, Said("ACTIVE"), SILENCE, Said(SUCCEEDED)])

    build(far, 60.0, 1.0)()

    assert waits == [2.0, 4.0, 8.0, 1.0, 2.0]


@ENGINES
def test_the_wait_between_unanswered_questions_stops_growing_at_its_limit(
    build: Callable[[_FarSide, float, float], Callable[[], Ran]],
    module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waits: list[float] = []
    monkeypatch.setattr(module.time, "sleep", waits.append)
    far = _FarSide([SILENCE, SILENCE, SILENCE, SILENCE, Said(SUCCEEDED)])
    limit = module.UNANSWERED_WAIT_LIMIT

    build(far, 600.0, limit / 4)()

    assert waits == [limit / 2, limit, limit, limit]


@ENGINES
def test_a_far_side_that_never_answers_has_the_work_handed_off_by_its_reference(
    build: Callable[[_FarSide, float, float], Callable[[], Ran]], module: ModuleType
) -> None:
    far = _FarSide([SILENCE])

    with pytest.raises(WorkHandedOffError) as handed:
        build(far, 0.05, 0.0)()

    assert handed.value.reference == "task-1"
    assert far.asked > 1
