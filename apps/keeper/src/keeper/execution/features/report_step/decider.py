"""The decision: what reporting one step of an execution produces.

Update-style, so the state comes in already folded and `new_id` is
absent: this command names its stream rather than creating one.

One of five events, chosen by the outcome the caller reported. That is
what puts this slice outside the command-to-event derivation check,
which covers slices emitting exactly one event.

Pure. No awaits, no ports, no clock.
"""

import re
from datetime import datetime

from keeper.execution.aggregates.execution import (
    EXECUTION_STEP_CAUSE_MAX_LENGTH,
    EXECUTION_STEP_CAUSE_PATTERN,
    Execution,
    ExecutionAlreadyEndedError,
    ExecutionNotFoundError,
    ExecutionStatus,
    ExecutionStepAlreadyReportedError,
    ExecutionStepBroken,
    ExecutionStepCannotBeReportedError,
    ExecutionStepDone,
    ExecutionStepHandedOff,
    ExecutionStepOutOfRangeError,
    ExecutionStepRefused,
    ExecutionStepSkipped,
    InvalidStepReportError,
    StepOutcome,
)
from keeper.execution.features.report_step.command import ReportExecutionStep

StepEvent = (
    ExecutionStepDone
    | ExecutionStepRefused
    | ExecutionStepBroken
    | ExecutionStepSkipped
    | ExecutionStepHandedOff
)
"""The five events this slice can produce, one per outcome."""

_DETAIL_FIELDS: dict[StepOutcome, frozenset[str]] = {
    StepOutcome.DONE: frozenset({"engine_reference"}),
    StepOutcome.REFUSED: frozenset(),
    StepOutcome.BROKEN: frozenset({"cause"}),
    StepOutcome.SKIPPED: frozenset(),
    StepOutcome.HANDED_OFF: frozenset({"engine_reference"}),
}
"""Which detail fields each outcome is allowed to carry.

A table rather than four branches of ifs, because the stray-field check
is the same question asked four times and the answer is data.

Allowed, not required, with two exceptions that are required in their
own arms below, where the message can say what is missing. A break that
does not name what was raised is a report a reader cannot act on. An
handed-off step that names no reference is work nobody can find again,
which is worse: the record would say something was started somewhere
and give no way to ask how it ended.

A done step may legitimately carry no engine reference, because a set
opens no run. That is the same field under a different rule, and the
difference is which question the reference answers: where the output
went, or how the work finished.

Two outcomes now carry nothing. A refusal joined skipped there when the
holder and the overlap came off the step, for the reason `state.py`
gives.
"""


_CLASS_NAME = re.compile(EXECUTION_STEP_CAUSE_PATTERN)


def _supplied(command: ReportExecutionStep) -> frozenset[str]:
    """Which detail fields the caller actually filled in."""
    filled: set[str] = set()
    if command.engine_reference is not None:
        filled.add("engine_reference")
    if command.cause is not None:
        filled.add("cause")
    return frozenset(filled)


def _refuse_more_than_a_class_name(cause: str) -> None:
    """Refuse a cause carrying anything beyond the name of what was raised.

    Made here and not in the aggregate, where every other bounded string
    is checked twice: on the way in and again on the way out of the log.
    The log holds breaks reported with their message before this check
    existed, so a check on the way out would make each of their
    executions unreadable. The state module gives the rule and what it
    means for those rows.

    `fullmatch` rather than `match`, because the pattern's `$` would
    otherwise accept a name followed by a newline.
    """
    if len(cause) > EXECUTION_STEP_CAUSE_MAX_LENGTH:
        msg = (
            "A broken step's cause is the class name of what was raised, at most "
            f"{EXECUTION_STEP_CAUSE_MAX_LENGTH} characters, and this one is {len(cause)}"
        )
        raise InvalidStepReportError(msg)
    if _CLASS_NAME.fullmatch(cause) is None:
        msg = (
            "A broken step's cause is the class name of what was raised, matching "
            f"{EXECUTION_STEP_CAUSE_PATTERN}, and never its message"
        )
        raise InvalidStepReportError(msg)


def decide(
    state: Execution | None,
    command: ReportExecutionStep,
    *,
    now: datetime,
) -> list[StepEvent]:
    """Decide the event produced by reporting one step.

    Invariants:
      - State must not be None, or no such execution was recorded
        -> ExecutionNotFoundError
      - The execution must not have ended
        -> ExecutionAlreadyEndedError
      - The index must name a step the execution holds
        -> ExecutionStepOutOfRangeError
      - The execution must not be parked
        -> ExecutionStepCannotBeReportedError
      - That step must not already have an outcome
        -> ExecutionStepAlreadyReportedError
      - The details must belong to the outcome reported, and the two
        outcomes that cannot be read without one must carry it
        -> InvalidStepReportError
      - A broken step's cause must be a class name and nothing more: a
        bare identifier within the bound
        -> InvalidStepReportError

    A step reported handed off is terminal here, the way the other four
    are: no second report lands for it. How the work it named actually
    ended arrives as an engine report against the same step, which is a
    different command on a different axis.

    The order matters for what a caller learns. An execution that has ended is
    refused before the index is looked at, because the execution being closed
    is the more useful fact: a caller told its index was out of range
    would go looking for an off-by-one that is not there.

    A parked execution is refused after the index is checked and before
    the step is: a step report there is a driver walking past work that
    has not finished, which is worth saying even when the step it named
    was the handed-off one. A `READY` execution takes a report the way a
    dispatched one does, because claiming is not a gate on reporting and
    nothing it waits on is still running.

    A second report for one step is refused rather than absorbed. It is
    either a repeated send, which the idempotency wrapper is there to
    catch first, or two drivers reporting one execution, which is a fault
    worth surfacing rather than resolving by whichever arrived last.

    Nothing here checks that the steps arrive in order, and the omission
    is deliberate. A driver executions sequentially, so out-of-order arrival
    would mean retries overtaking each other on the wire, and a rule
    against it would refuse a report that is perfectly true. What a
    reader needs is which steps have outcomes, which the record answers
    whatever order they landed in.

    Nothing checks the engine reference either. Whatever watches the
    engine records that run on its own schedule, so at this moment the
    run may not exist anywhere yet, and a check would refuse the common
    case.
    """
    if state is None:
        raise ExecutionNotFoundError(command.execution_id)
    if state.ended:
        raise ExecutionAlreadyEndedError(command.execution_id)
    if not 0 <= command.index < state.step_count:
        raise ExecutionStepOutOfRangeError(command.execution_id, command.index, state.step_count)
    if state.status is ExecutionStatus.PARKED:
        raise ExecutionStepCannotBeReportedError(command.execution_id, command.index, state.status)
    if state.steps[command.index].is_reported:
        raise ExecutionStepAlreadyReportedError(command.execution_id, command.index)

    stray = _supplied(command) - _DETAIL_FIELDS[command.outcome]
    if stray:
        msg = f"A step reported as {command.outcome} may not carry {', '.join(sorted(stray))}"
        raise InvalidStepReportError(msg)

    match command.outcome:
        case StepOutcome.DONE:
            return [
                ExecutionStepDone(
                    execution_id=command.execution_id,
                    index=command.index,
                    engine_reference=command.engine_reference,
                    occurred_at=now,
                )
            ]
        case StepOutcome.REFUSED:
            return [
                ExecutionStepRefused(
                    execution_id=command.execution_id,
                    index=command.index,
                    occurred_at=now,
                )
            ]
        case StepOutcome.BROKEN:
            if command.cause is None:
                msg = "A broken step must name what was raised"
                raise InvalidStepReportError(msg)
            _refuse_more_than_a_class_name(command.cause)
            return [
                ExecutionStepBroken(
                    execution_id=command.execution_id,
                    index=command.index,
                    cause=command.cause,
                    occurred_at=now,
                )
            ]
        case StepOutcome.SKIPPED:
            return [
                ExecutionStepSkipped(
                    execution_id=command.execution_id,
                    index=command.index,
                    occurred_at=now,
                )
            ]
        case StepOutcome.HANDED_OFF:
            if command.engine_reference is None:
                msg = "An handed-off step must name the work that is still running"
                raise InvalidStepReportError(msg)
            return [
                ExecutionStepHandedOff(
                    execution_id=command.execution_id,
                    index=command.index,
                    engine_reference=command.engine_reference,
                    occurred_at=now,
                )
            ]


__all__ = ["StepEvent", "decide"]
