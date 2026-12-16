"""Relay the pursuit: authorize, decide against the ceiling, append.

Create-style on its own stream, as starting is, so there is no load-and-fold
and `state=None` goes straight to the decider.

Authorized as its own command at the beamline the pursuit names, so a
relay holding it at one beamline is refused at every other, and a
principal holding only `StartPursuit` cannot reach this door. The ceiling
is the deployment's, handed in when the context is wired.
"""

from collections.abc import Mapping
from typing import Protocol
from uuid import UUID

from keeper.infrastructure.kernel import Kernel
from keeper.infrastructure.logging import get_logger
from keeper.infrastructure.ports import Deny
from keeper.infrastructure.slices.envelope import to_new_event
from keeper.pursuit.aggregates.pursuit import PURSUIT_STREAM_TYPE, BudgetDimension, to_payload
from keeper.pursuit.features.relay_pursuit.command import RelayPursuit
from keeper.pursuit.features.relay_pursuit.decider import decide
from keeper.shared.reserved_ids import NIL_SENTINEL_ID
from keeper.shared.unauthorized import UnauthorizedError

_COMMAND_NAME = "RelayPursuit"

_log = get_logger(__name__)


class Handler(Protocol):
    """The bare handler, before the wrapping the wire module applies."""

    async def __call__(
        self,
        command: RelayPursuit,
        *,
        principal_id: UUID,
        correlation_id: UUID,
        causation_id: UUID | None = None,
        surface_id: UUID = NIL_SENTINEL_ID,
    ) -> UUID: ...


class IdempotentHandler(Protocol):
    """The same handler once the idempotency wrapper is around it.

    One extra keyword. None means behave exactly like the bare handler,
    which is what every caller without a retry key gets.
    """

    async def __call__(
        self,
        command: RelayPursuit,
        *,
        principal_id: UUID,
        correlation_id: UUID,
        causation_id: UUID | None = None,
        surface_id: UUID = NIL_SENTINEL_ID,
        idempotency_key: str | None = None,
    ) -> UUID: ...


def bind(deps: Kernel, ceiling: Mapping[BudgetDimension, int]) -> Handler:
    """Build the handler, closed over the process-wide dependencies and the deployment's ceiling."""

    async def handler(
        command: RelayPursuit,
        *,
        principal_id: UUID,
        correlation_id: UUID,
        causation_id: UUID | None = None,
        surface_id: UUID = NIL_SENTINEL_ID,
    ) -> UUID:
        decision = await deps.authz.authorize(
            principal_id=principal_id,
            command_name=_COMMAND_NAME,
            surface_id=surface_id,
            beamline=command.beamline.value,
        )
        if isinstance(decision, Deny):
            _log.info(
                "relay_pursuit.denied",
                command_name=_COMMAND_NAME,
                beamline=command.beamline.value,
                principal_id=str(principal_id),
                correlation_id=str(correlation_id),
                reason=decision.reason,
            )
            raise UnauthorizedError(decision.reason)

        new_id = deps.id_generator.new_id()
        events = decide(
            None,
            command,
            actor_id=principal_id,
            now=deps.clock.now(),
            new_id=new_id,
            ceiling=ceiling,
        )

        await deps.event_store.append(
            PURSUIT_STREAM_TYPE,
            new_id,
            0,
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
            "relay_pursuit.success",
            command_name=_COMMAND_NAME,
            pursuit_id=str(new_id),
            beamline=command.beamline.value,
            places=list(command.places),
            compute_places=list(command.compute_places),
            budget=sorted(dimension.value for dimension in command.budget.limits),
            issuer=command.approver.issuer,
            principal_id=str(principal_id),
            correlation_id=str(correlation_id),
        )
        return new_id

    return handler


__all__ = ["Handler", "IdempotentHandler", "bind"]
