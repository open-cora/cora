"""The decision: what asking to cancel a step produces.

Update-style, so the state comes in already folded and `new_id` is
absent: this command names its stream rather than creating one.

Pure. No awaits, no ports, no clock.
"""

from datetime import datetime

from keeper.execution.aggregates.execution import (
    Execution,
    ExecutionAlreadyEndedError,
    ExecutionCancellationRequested,
    ExecutionStatus,
    ExecutionStepCannotBeCancelledError,
    ExecutionStepNotFoundError,
    StepOutcome,
)
from keeper.execution.features.request_execution_cancellation.command import (
    RequestExecutionCancellation,
)


def decide(
    state: Execution,
    command: RequestExecutionCancellation,
    *,
    now: datetime,
) -> list[ExecutionCancellationRequested]:
    """Decide the events produced by asking to cancel a step.

    The state is never None here: the handler loads it first, because the
    beamline it authorizes against is written on it.

    Invariants:
      - The execution must not have ended
        -> ExecutionAlreadyEndedError
      - It must hold the step named
        -> ExecutionStepNotFoundError
      - It must be parked, at that step, the step must have handed its
        work off, and no cancel may have been asked for already
        -> ExecutionStepCannotBeCancelledError

    Only a parked execution, because a handed-off step's work is the only
    work this system knows to be running somewhere it cannot see, and a
    parked execution is the only one waiting on it. A step still being
    walked has its driver right there, and stopping that is a different
    act with a different actor.

    A ready execution is refused with the rest, because ready means the
    work's engine already ended it, so there is nothing left to stop. That
    is also why no check here reads the engine's state: the fold never
    leaves an execution parked once the step it waits on has ended.
    """
    if state.ended:
        raise ExecutionAlreadyEndedError(command.execution_id)
    step = next((step for step in state.steps if step.id == command.step_id), None)
    if step is None:
        raise ExecutionStepNotFoundError(command.execution_id, command.step_id)
    why = _why_not(state, command)
    if why:
        raise ExecutionStepCannotBeCancelledError(command.execution_id, command.step_id, why)
    return [
        ExecutionCancellationRequested(
            execution_id=command.execution_id, step_id=command.step_id, occurred_at=now
        )
    ]


def _why_not(state: Execution, command: RequestExecutionCancellation) -> str:
    """Why this step's work cannot be cancelled, or nothing when it can."""
    if state.status is not ExecutionStatus.PARKED:
        return f"the execution is {state.status.value}, and only a parked one waits on work"
    waited_on = state.last_reported
    if waited_on is None or waited_on.id != command.step_id:
        return "the execution is not parked at this step"
    if waited_on.outcome is not StepOutcome.HANDED_OFF:
        return "the step handed nothing off"
    if waited_on.cancel_requested:
        return "a cancel was asked for already"
    return ""


__all__ = ["decide"]
