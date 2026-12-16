"""HTTP door for reading one pursuit.

`GET /pursuits/{pursuit_id}`.

The response carries the whole authorization rather than a summary of it,
because every field is what somebody would be reading it to check: what
was permitted, at which beamline, over which devices and places, within
what, by whom, and whether it is still standing. A shape that left one out would send a
reader to the log.

`budget` comes back keyed by dimension, the same shape it went in as. A
list of pairs would make a client that only cares about one dimension
walk the whole thing.

The rounds come with it, the way an execution's steps come with the
execution. A summary carries a count, which says how far a pursuit has
got and not where it is: a count cannot tell an open round waiting on a
thinker from one that closed, and both leave the pursuit Running with
nothing else to distinguish them. Whatever drives a pursuit has to know
which of the two it is looking at, and the aggregate is explicit that
such a driver must survive being restarted and being duplicated, neither
of which it can do from memory. So the list is here rather than left to
be inferred.

The adoptions come beside them, because they are the rest of what the
pursuit caused. A reader who saw only the rounds would count fewer
executions than `spent` reports and could not tell which ones were missing.

`spent` and `exhausted_by` are read at the moment of the request, and
nothing else in the response is. A pursuit that has run out still reads
Running, because running out is worked out rather than recorded, so
without these two a driver refused every round could not tell why and a
person could not see that the loop has nothing left to spend.

`held_for` and `held_because` say why a held pursuit is waiting: how the
round that holds it ended, and the word its thinker named, if it named one.
The listing carries the first and not the second, because the second lives
on the inquiry and a page of pursuits would need a column for it.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field

from keeper.infrastructure.request import (
    ErrorResponse,
    get_correlation_id,
    get_principal_id,
    get_surface_id,
)
from keeper.pursuit.aggregates.pursuit import BudgetDimension, PursuitStatus, RoundOutcome
from keeper.pursuit.features.get_pursuit.handler import Handler
from keeper.pursuit.features.get_pursuit.query import GetPursuit


class PursuitRoundResponse(BaseModel):
    """One turn of the loop: what it observed, and what became of it.

    `outcome` is null while the round is open, which is the one fact a
    count cannot carry and the reason this list exists.

    `proposal_id` and `dispatched_id` are set together and only on an
    advance. Neither appears without the other.
    """

    index: int
    execution_id: UUID
    inquiry_id: UUID
    outcome: RoundOutcome | None = None
    proposal_id: UUID | None = None
    dispatched_id: UUID | None = None


class PursuitAdoptionResponse(BaseModel):
    """Work started on the pursuit's authority by a proposal adopted under it, not by a round."""

    proposal_id: UUID
    dispatched_id: UUID


class ApproverResponse(BaseModel):
    """The person a relay said approved a pursuit, by the relay's id for them."""

    issuer: str = Field(description="The identity system the subject belongs to.")
    subject: str = Field(description="The person's opaque id inside that system.")


class PursuitResponse(BaseModel):
    """One pursuit, as somebody checking what it may do reads it."""

    pursuit_id: UUID
    actor_id: UUID = Field(description="Who authorized it.")
    goal: str
    beamline: str
    scopes: list[str]
    places: list[str] = Field(
        description="Where its runs may read, write and move data. Empty authorizes none."
    )
    compute_places: list[str] = Field(
        description="Where its runs may process data. Empty authorizes none."
    )
    budget: dict[BudgetDimension, int]
    started_at: str
    status: PursuitStatus = Field(
        description=(
            "Running while it may still authorize work, Held while it waits for a "
            "person to resume or withdraw it, Stopped once it may not."
        )
    )
    approver: ApproverResponse | None = Field(
        default=None,
        description=(
            "Who a relay said approved it, when a relay started it; null when a "
            "principal started it on its own authority. A claim the relay made, "
            "not an identity this system checked."
        ),
    )
    stopped_by: UUID | None = Field(
        default=None,
        description="Who withdrew it, when that is how it stopped.",
    )
    spent: dict[BudgetDimension, int] = Field(
        description=(
            "What it has consumed so far in every dimension, bounded or not, as of this request."
        )
    )
    exhausted_by: BudgetDimension | None = Field(
        default=None,
        description=(
            "The first bounded dimension with nothing left, or null. A pursuit "
            "that has run out still reads Running, and no round can open on it."
        ),
    )
    held_for: RoundOutcome | None = Field(
        default=None,
        description=(
            "While Held, how the round that holds it ended: Stalled when the thinker "
            "saw nothing to run next, Referred when it asked for a person."
        ),
    )
    held_because: str | None = Field(
        default=None,
        description=(
            "While Held, the one word the holding round's thinker named for why, if it named one."
        ),
    )
    rounds: list[PursuitRoundResponse] = Field(
        default_factory=list[PursuitRoundResponse],
        description="Every round it has opened, in the order it opened them.",
    )
    adoptions: list[PursuitAdoptionResponse] = Field(
        default_factory=list[PursuitAdoptionResponse],
        description=(
            "Every proposal adopted under it outside a round, in the order adopted. "
            "Each counts as an execution against its budget and none as a round."
        ),
    )


def _get_handler(request: Request) -> Handler:
    handler: Handler = request.app.state.pursuit.get_pursuit
    return handler


router = APIRouter(tags=["pursuit"])


@router.get(
    "/pursuits/{pursuit_id}",
    response_model=PursuitResponse,
    responses={
        status.HTTP_403_FORBIDDEN: {
            "model": ErrorResponse,
            "description": "The calling principal may not read pursuits.",
        },
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "No pursuit with that id.",
        },
    },
    summary="Read a pursuit",
)
async def get_pursuit(
    pursuit_id: UUID,
    handler: Annotated[Handler, Depends(_get_handler)],
    cid: Annotated[UUID, Depends(get_correlation_id)],
    principal_id: Annotated[UUID, Depends(get_principal_id)],
    surface_id: Annotated[UUID, Depends(get_surface_id)],
) -> PursuitResponse:
    reading = await handler(
        GetPursuit(pursuit_id=pursuit_id),
        principal_id=principal_id,
        correlation_id=cid,
        surface_id=surface_id,
    )
    pursuit = reading.pursuit
    return PursuitResponse(
        pursuit_id=pursuit.id,
        actor_id=pursuit.actor_id,
        goal=pursuit.goal.value,
        beamline=pursuit.beamline.value,
        scopes=list(pursuit.scopes),
        places=list(pursuit.places),
        compute_places=list(pursuit.compute_places),
        budget=dict(pursuit.budget.limits),
        started_at=pursuit.started_at.isoformat(),
        status=pursuit.status,
        stopped_by=pursuit.stopped_by,
        approver=(
            None
            if pursuit.approver is None
            else ApproverResponse(issuer=pursuit.approver.issuer, subject=pursuit.approver.subject)
        ),
        spent=dict(reading.spent),
        exhausted_by=reading.exhausted_by,
        held_for=pursuit.held_for,
        held_because=reading.held_because,
        rounds=[
            PursuitRoundResponse(
                index=turn.index,
                execution_id=turn.execution_id,
                inquiry_id=turn.inquiry_id,
                outcome=turn.outcome,
                proposal_id=turn.proposal_id,
                dispatched_id=turn.dispatched_id,
            )
            for turn in pursuit.rounds
        ],
        adoptions=[
            PursuitAdoptionResponse(
                proposal_id=adoption.proposal_id, dispatched_id=adoption.dispatched_id
            )
            for adoption in pursuit.adoptions
        ],
    )
