"""HTTP door for relaying a pursuit.

`POST /pursuits/relayed`, carrying everything `POST /pursuits` does and the
person whose approval the relay is passing on.

A relay is whatever hears a person say yes somewhere this system cannot
see, a chat, a form, a terminal, and holds a principal of its own. The body
names the person as the relay knows them, `approver.issuer` for the
identity system and `approver.subject` for the person's id in it, and this
system records both as the relay's claim.

Refused with 403 for a pursuit wider than the deployment's ceiling, which
is a limit on what a relay may stand in for rather than something wrong
with the request, so a caller should ask the person to start it on the
beamline's own authority rather than retry.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, status
from pydantic import BaseModel, Field

from keeper.infrastructure.request import (
    ErrorResponse,
    get_correlation_id,
    get_principal_id,
    get_surface_id,
)
from keeper.pursuit.aggregates.pursuit import (
    PURSUIT_APPROVER_MAX_LENGTH,
    PURSUIT_BEAMLINE_MAX_LENGTH,
    PURSUIT_GOAL_MAX_LENGTH,
    PURSUIT_MAX_PLACES,
    PURSUIT_MAX_SCOPES,
    PURSUIT_PLACE_MAX_LENGTH,
    PURSUIT_SCOPE_MAX_LENGTH,
    Approver,
    Budget,
    BudgetDimension,
    PursuitBeamline,
    PursuitGoal,
)
from keeper.pursuit.features.relay_pursuit.command import RelayPursuit
from keeper.pursuit.features.relay_pursuit.handler import IdempotentHandler


class ApproverBody(BaseModel):
    """The person whose yes this carries, as the relay knows them."""

    issuer: str = Field(
        min_length=1,
        max_length=PURSUIT_APPROVER_MAX_LENGTH,
        description="The identity system the person is known by, such as a chat workspace.",
    )
    subject: str = Field(
        min_length=1,
        max_length=PURSUIT_APPROVER_MAX_LENGTH,
        description=(
            "The person's opaque id in that system, never their name or address. "
            "An @ or a space is refused."
        ),
    )


class RelayPursuitRequest(BaseModel):
    """What is being authorized, how far it may go, and on whose word.

    `scopes` is what the loop may drive and is the narrower of the two
    safety-bearing fields, so it is required rather than defaulted to
    everything. There is no way to spell "any scope" and that is
    deliberate.
    """

    goal: str = Field(
        min_length=1,
        max_length=PURSUIT_GOAL_MAX_LENGTH,
        description="What the loop is toward. Every inquiry it opens carries this unchanged.",
    )
    beamline: str = Field(
        min_length=1,
        max_length=PURSUIT_BEAMLINE_MAX_LENGTH,
        description="Which beamline everything inside this pursuit runs at, such as 2-bm.",
    )
    scopes: list[Annotated[str, Field(min_length=1, max_length=PURSUIT_SCOPE_MAX_LENGTH)]] = Field(
        min_length=1,
        max_length=PURSUIT_MAX_SCOPES,
        description="What the loop may drive. There is no way to spell any scope.",
    )
    places: list[Annotated[str, Field(min_length=1, max_length=PURSUIT_PLACE_MAX_LENGTH)]] = Field(
        default_factory=list,
        max_length=PURSUIT_MAX_PLACES,
        description=(
            "Where the loop's runs may read, write and move data, such as 2-bm. A run "
            "naming any other place refuses its round. Empty authorizes none."
        ),
    )
    compute_places: list[
        Annotated[str, Field(min_length=1, max_length=PURSUIT_PLACE_MAX_LENGTH)]
    ] = Field(
        default_factory=list,
        max_length=PURSUIT_MAX_PLACES,
        description=(
            "Where the loop's runs may process data. A run processing anywhere else "
            "refuses its round. Empty authorizes none."
        ),
    )
    budget: dict[BudgetDimension, int] = Field(
        min_length=1,
        description=(
            "Bounded consumption, keyed by dimension, whichever runs out first. "
            "At least one, and every limit positive, and inside the deployment's ceiling."
        ),
    )
    approver: ApproverBody = Field(description="The person whose approval this carries.")


class RelayPursuitResponse(BaseModel):
    """The id of the pursuit that was authorized."""

    pursuit_id: UUID


def _get_handler(request: Request) -> IdempotentHandler:
    handler: IdempotentHandler = request.app.state.pursuit.relay_pursuit
    return handler


router = APIRouter(tags=["pursuit"])


@router.post(
    "/pursuits/relayed",
    status_code=status.HTTP_201_CREATED,
    response_model=RelayPursuitResponse,
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": (
                "The goal, the beamline, the scopes, the places or the budget is not well-formed."
            ),
        },
        status.HTTP_403_FORBIDDEN: {
            "model": ErrorResponse,
            "description": (
                "The calling principal may not relay pursuits at that beamline, or the "
                "budget is wider than this deployment lets a relay start."
            ),
        },
    },
    summary="Relay a pursuit a person approved",
)
async def post_relayed_pursuits(
    body: RelayPursuitRequest,
    handler: Annotated[IdempotentHandler, Depends(_get_handler)],
    cid: Annotated[UUID, Depends(get_correlation_id)],
    principal_id: Annotated[UUID, Depends(get_principal_id)],
    surface_id: Annotated[UUID, Depends(get_surface_id)],
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            description="Replay the same key to get the same pursuit back, not a second one.",
        ),
    ] = None,
) -> RelayPursuitResponse:
    pursuit_id = await handler(
        RelayPursuit(
            goal=PursuitGoal(body.goal),
            beamline=PursuitBeamline(body.beamline),
            scopes=tuple(body.scopes),
            budget=Budget(dict(body.budget)),
            places=tuple(body.places),
            compute_places=tuple(body.compute_places),
            approver=Approver(issuer=body.approver.issuer, subject=body.approver.subject),
        ),
        principal_id=principal_id,
        correlation_id=cid,
        surface_id=surface_id,
        idempotency_key=idempotency_key,
    )
    return RelayPursuitResponse(pursuit_id=pursuit_id)
