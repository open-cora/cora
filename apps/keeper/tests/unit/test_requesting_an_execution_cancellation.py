"""Somebody may ask for the work a parked execution waits on to be stopped, and only that work.

The decider says which step's work can be asked about: the one a parked
execution waits on, handed off, not yet ended by its engine, and not asked
about already. The fold marks that step and leaves the execution where it
was, because asking is not stopping, and the walk stays parked until the
work's engine reports how it ended.
"""

from datetime import UTC, datetime
from uuid import UUID

import pytest

from keeper.execution.aggregates.execution import (
    DispatchedStep,
    Execution,
    ExecutionAlreadyEndedError,
    ExecutionCancellationRequested,
    ExecutionClaimed,
    ExecutionDispatched,
    ExecutionEnded,
    ExecutionEvent,
    ExecutionParked,
    ExecutionStatus,
    ExecutionStepCannotBeCancelledError,
    ExecutionStepDone,
    ExecutionStepEngineAborted,
    ExecutionStepEngineCompleted,
    ExecutionStepEngineStarted,
    ExecutionStepHandedOff,
    ExecutionStepNotFoundError,
    fold,
)
from keeper.execution.features.request_execution_cancellation import (
    RequestExecutionCancellation,
    decide,
)

pytestmark = pytest.mark.unit

_NOW = datetime(2026, 12, 14, 15, 0, tzinfo=UTC)
_ID = UUID(int=1)
_STEP_IDS = (UUID(int=11), UUID(int=12), UUID(int=13))
_COLLECT, _MOVE, _PROCESS = _STEP_IDS


def _walk(*after: ExecutionEvent) -> Execution:
    """Fold a three-step execution: collect, move, process, then whatever follows."""
    state = fold(
        [
            ExecutionDispatched(
                execution_id=_ID,
                procedure_id=UUID(int=7),
                procedure_name="collect_then_move",
                beamline="19-bm",
                steps=[
                    DispatchedStep(id=step_id, describes=text, procedure_step_id=UUID(int=20 + n))
                    for n, (step_id, text) in enumerate(
                        zip(_STEP_IDS, ("run collect", "run move", "run process"), strict=True)
                    )
                ],
                routines=["collect", "move", "process"],
                occurred_at=_NOW,
            ),
            *after,
        ]
    )
    assert state is not None
    return state


def _handed_off(index: int) -> ExecutionStepHandedOff:
    return ExecutionStepHandedOff(
        execution_id=_ID, index=index, engine_reference=f"task-{index}", occurred_at=_NOW
    )


_CLAIMED = ExecutionClaimed(execution_id=_ID, occurred_at=_NOW)
_COLLECTED = ExecutionStepDone(execution_id=_ID, index=0, engine_reference=None, occurred_at=_NOW)
_PARKED = ExecutionParked(execution_id=_ID, occurred_at=_NOW)
_PARKED_AT_THE_MOVE = (_CLAIMED, _COLLECTED, _handed_off(1), _PARKED)
_ASKED = ExecutionCancellationRequested(execution_id=_ID, step_id=_MOVE, occurred_at=_NOW)


def _cancel(step_id: UUID = _MOVE) -> RequestExecutionCancellation:
    return RequestExecutionCancellation(execution_id=_ID, step_id=step_id)


def test_asking_to_cancel_the_step_a_parked_execution_waits_on_emits_one_request() -> None:
    events = decide(_walk(*_PARKED_AT_THE_MOVE), _cancel(), now=_NOW)

    assert events == [_ASKED]


def test_a_request_marks_its_step_and_leaves_the_execution_parked() -> None:
    state = _walk(*_PARKED_AT_THE_MOVE, _ASKED)

    assert state.status is ExecutionStatus.PARKED
    assert [step.cancel_requested for step in state.steps] == [False, True, False]


def test_work_aborted_after_a_request_makes_the_execution_ready_as_any_ending_does() -> None:
    aborted = ExecutionStepEngineAborted(execution_id=_ID, step_id=_MOVE, occurred_at=_NOW)

    state = _walk(*_PARKED_AT_THE_MOVE, _ASKED, aborted)

    assert state.status is ExecutionStatus.READY


@pytest.mark.parametrize(
    ("before", "step_id", "why"),
    [
        ((_CLAIMED, _COLLECTED, _handed_off(1)), _MOVE, "only a parked one waits"),
        (_PARKED_AT_THE_MOVE, _COLLECT, "not parked at this step"),
        (_PARKED_AT_THE_MOVE, _PROCESS, "not parked at this step"),
        (
            (
                *_PARKED_AT_THE_MOVE,
                ExecutionStepEngineStarted(
                    execution_id=_ID, step_id=_MOVE, engine_reference="task-1", occurred_at=_NOW
                ),
                ExecutionStepEngineCompleted(execution_id=_ID, step_id=_MOVE, occurred_at=_NOW),
            ),
            _MOVE,
            "Ready",
        ),
        ((*_PARKED_AT_THE_MOVE, _ASKED), _MOVE, "asked for already"),
    ],
)
def test_a_request_for_work_nothing_waits_on_or_already_asked_about_is_refused(
    before: tuple[ExecutionEvent, ...], step_id: UUID, why: str
) -> None:
    with pytest.raises(ExecutionStepCannotBeCancelledError, match=why):
        decide(_walk(*before), _cancel(step_id), now=_NOW)


def test_a_request_for_a_step_whose_engine_ended_the_work_before_parking_is_refused() -> None:
    ended_first = (
        _CLAIMED,
        _COLLECTED,
        _handed_off(1),
        ExecutionStepEngineStarted(
            execution_id=_ID, step_id=_MOVE, engine_reference="task-1", occurred_at=_NOW
        ),
        ExecutionStepEngineAborted(execution_id=_ID, step_id=_MOVE, occurred_at=_NOW),
        _PARKED,
    )

    with pytest.raises(ExecutionStepCannotBeCancelledError, match="Ready"):
        decide(_walk(*ended_first), _cancel(), now=_NOW)


def test_a_request_naming_a_step_the_execution_does_not_hold_is_not_found() -> None:
    with pytest.raises(ExecutionStepNotFoundError):
        decide(_walk(*_PARKED_AT_THE_MOVE), _cancel(UUID(int=99)), now=_NOW)


def test_a_request_for_an_ended_execution_is_refused_as_late() -> None:
    ended = (*_PARKED_AT_THE_MOVE, ExecutionEnded(execution_id=_ID, occurred_at=_NOW))

    with pytest.raises(ExecutionAlreadyEndedError):
        decide(_walk(*ended), _cancel(), now=_NOW)
