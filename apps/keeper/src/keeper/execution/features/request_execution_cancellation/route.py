"""HTTP door for asking to cancel a step.

`POST /executions/{execution_id}/steps/{step_id}/cancel`, with no body. A
verb in the path, the shape every transition on this stream takes: it names
a move the domain either allows or refuses.

A 204 says the request was recorded, not that anything stopped. The driver
that holds the work passes it on, and how the work ended reaches the step as
an engine report, aborted when the stopping took.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status

from keeper.execution.features.request_execution_cancellation.command import (
    RequestExecutionCancellation,
)
from keeper.execution.features.request_execution_cancellation.handler import Handler
from keeper.infrastructure.request import (
    ErrorResponse,
    get_correlation_id,
    get_principal_id,
    get_surface_id,
)


def _get_handler(request: Request) -> Handler:
    handler: Handler = request.app.state.execution.request_execution_cancellation
    return handler


router = APIRouter(tags=["execution"])


@router.post(
    "/executions/{execution_id}/steps/{step_id}/cancel",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        status.HTTP_403_FORBIDDEN: {
            "model": ErrorResponse,
            "description": "The calling principal may not cancel work at this execution's "
            "beamline.",
        },
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "No execution has that id, or it holds no such step.",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "The execution has ended, is not parked at this step, the step "
            "handed nothing off or its work already ended, a cancel was asked for already, "
            "or the execution was changed concurrently.",
        },
    },
    summary="Ask for the work a parked step handed off to be stopped",
)
async def post_step_cancel(
    execution_id: UUID,
    step_id: UUID,
    handler: Annotated[Handler, Depends(_get_handler)],
    cid: Annotated[UUID, Depends(get_correlation_id)],
    principal_id: Annotated[UUID, Depends(get_principal_id)],
    surface_id: Annotated[UUID, Depends(get_surface_id)],
) -> None:
    await handler(
        RequestExecutionCancellation(execution_id=execution_id, step_id=step_id),
        principal_id=principal_id,
        correlation_id=cid,
        surface_id=surface_id,
    )
