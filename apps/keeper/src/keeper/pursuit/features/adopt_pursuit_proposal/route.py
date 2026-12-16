"""HTTP door for adopting a proposal under a pursuit.

`POST /pursuits/{pursuit_id}/proposals/{proposal_id}/adopt`, with no body.

No body, because the two things adoption elsewhere asks for are the
pursuit's. The beamline and the devices were stated when the pursuit was
approved, and a field here would let a caller widen either.

201, because an execution is always created, and the response names it,
which is the one thing a caller cannot work out for itself and the thing
it will watch.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel

from keeper.infrastructure.request import (
    ErrorResponse,
    get_correlation_id,
    get_principal_id,
    get_surface_id,
)
from keeper.pursuit.features.adopt_pursuit_proposal.command import AdoptPursuitProposal
from keeper.pursuit.features.adopt_pursuit_proposal.handler import Handler


class AdoptPursuitProposalResponse(BaseModel):
    """The execution the adoption dispatched, beside the two ids it was given."""

    pursuit_id: UUID
    proposal_id: UUID
    execution_id: UUID


def _get_handler(request: Request) -> Handler:
    handler: Handler = request.app.state.pursuit.adopt_pursuit_proposal
    return handler


router = APIRouter(tags=["pursuit"])


@router.post(
    "/pursuits/{pursuit_id}/proposals/{proposal_id}/adopt",
    status_code=status.HTTP_201_CREATED,
    response_model=AdoptPursuitProposalResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "A run's values no longer satisfy its operation's schema, or "
            "they name a setup the pursuit's beamline does not hold or override one with "
            "a setting it does not describe.",
        },
        status.HTTP_403_FORBIDDEN: {
            "model": ErrorResponse,
            "description": "The calling principal may not adopt under a pursuit at its beamline.",
        },
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "No pursuit or no proposal has that id, or an operation it "
            "proposes is gone.",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "The pursuit is held or stopped, has spent a budget dimension, "
            "or does not authorize a place or compute place a run names, a run is of an "
            "operation whose place use nobody has declared, or the proposal is no longer "
            "open, was adopted concurrently, or proposes an operation since retired.",
        },
    },
    summary="Adopt a proposal under a pursuit",
)
async def post_pursuit_proposal_adopt(
    pursuit_id: UUID,
    proposal_id: UUID,
    handler: Annotated[Handler, Depends(_get_handler)],
    cid: Annotated[UUID, Depends(get_correlation_id)],
    principal_id: Annotated[UUID, Depends(get_principal_id)],
    surface_id: Annotated[UUID, Depends(get_surface_id)],
) -> AdoptPursuitProposalResponse:
    execution_id = await handler(
        AdoptPursuitProposal(pursuit_id=pursuit_id, proposal_id=proposal_id),
        principal_id=principal_id,
        correlation_id=cid,
        surface_id=surface_id,
    )
    return AdoptPursuitProposalResponse(
        pursuit_id=pursuit_id, proposal_id=proposal_id, execution_id=execution_id
    )
