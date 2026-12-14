"""Ask to cancel a step: load, authorize at its beamline, decide, append.

The beamline an execution belongs to is written on the execution, so the
handler reads it before it authorizes, and asks about the beamline it
read. That is the decision retiring a procedure and revising a setup made
for the same reason, and `tests/architecture/test_beamline_commands_are_scoped.py`
names this slice beside them, so the beamline cannot quietly drop out of
the authorization.

Fenced, unlike parking, because the caller here is not the driver that
holds the walk. Whoever may cancel at one beamline may not cancel work
dispatched to another.

Update-style, so the execution is loaded with its version and the append is
made against it, which is what makes two requests racing produce one append
and one conflict.
"""

from typing import Protocol
from uuid import UUID

from keeper.execution.aggregates.execution import (
    EXECUTION_STREAM_TYPE,
    ExecutionNotFoundError,
    load_execution_with_version,
    to_payload,
)
from keeper.execution.features.request_execution_cancellation.command import (
    RequestExecutionCancellation,
)
from keeper.execution.features.request_execution_cancellation.decider import decide
from keeper.infrastructure.kernel import Kernel
from keeper.infrastructure.logging import get_logger
from keeper.infrastructure.ports import Deny
from keeper.infrastructure.slices.envelope import to_new_event
from keeper.shared.reserved_ids import NIL_SENTINEL_ID
from keeper.shared.unauthorized import UnauthorizedError

_COMMAND_NAME = "RequestExecutionCancellation"

_log = get_logger(__name__)


class Handler(Protocol):
    """The bare handler, before the wrapping the wire module applies."""

    async def __call__(
        self,
        command: RequestExecutionCancellation,
        *,
        principal_id: UUID,
        correlation_id: UUID,
        causation_id: UUID | None = None,
        surface_id: UUID = NIL_SENTINEL_ID,
    ) -> None: ...


def bind(deps: Kernel) -> Handler:
    """Build the handler, closed over the process-wide dependencies."""

    async def handler(
        command: RequestExecutionCancellation,
        *,
        principal_id: UUID,
        correlation_id: UUID,
        causation_id: UUID | None = None,
        surface_id: UUID = NIL_SENTINEL_ID,
    ) -> None:
        state, version = await load_execution_with_version(deps.event_store, command.execution_id)
        if state is None:
            raise ExecutionNotFoundError(command.execution_id)

        decision = await deps.authz.authorize(
            principal_id=principal_id,
            command_name=_COMMAND_NAME,
            surface_id=surface_id,
            beamline=state.beamline.value,
        )
        if isinstance(decision, Deny):
            _log.info(
                "request_execution_cancellation.denied",
                command_name=_COMMAND_NAME,
                execution_id=str(command.execution_id),
                step_id=str(command.step_id),
                beamline=state.beamline.value,
                principal_id=str(principal_id),
                correlation_id=str(correlation_id),
                reason=decision.reason,
            )
            raise UnauthorizedError(decision.reason)

        events = decide(state, command, now=deps.clock.now())

        await deps.event_store.append(
            EXECUTION_STREAM_TYPE,
            command.execution_id,
            version,
            [
                to_new_event(
                    event_type=type(event).__name__,
                    payload=to_payload(event),
                    occurred_at=event.occurred_at,
                    event_id=deps.id_generator.new_id(),
                    command_name=_COMMAND_NAME,
                    correlation_id=correlation_id,
                    causation_id=causation_id,
                    principal_id=principal_id,
                )
                for event in events
            ],
        )

        _log.info(
            "request_execution_cancellation.success",
            command_name=_COMMAND_NAME,
            execution_id=str(command.execution_id),
            step_id=str(command.step_id),
            beamline=state.beamline.value,
            principal_id=str(principal_id),
            correlation_id=str(correlation_id),
        )

    return handler


__all__ = ["Handler", "bind"]
