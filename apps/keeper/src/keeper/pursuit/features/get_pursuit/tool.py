"""MCP door for reading one pursuit.

The same handler the HTTP route uses, fetched per call so it sees the
bundle the lifespan wired rather than whatever existed at registration.

The output carries the whole authorization for the reason the route's does,
and it matters more here: an agent about to act inside a pursuit reads this
to find out what it may do, so a field left off would be a permission it
cannot see.

The rounds come with it for the reason the route gives, and the same
argument applies twice over to an agent: an open round is a question
already put, and one that cannot see it would ask again.

The adoptions come with them, so an agent sees the work it already started
under the pursuit as well as the work its rounds dispatched.

So do `spent` and `exhausted_by`, read at the moment of the call. An agent
deciding whether to put work forward inside a pursuit that has run out
would otherwise learn it only from a refusal. `held_for` and
`held_because` say why a held pursuit is waiting, for the person or agent
deciding whether to resume it.
"""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from mcp.server.fastmcp import Context, FastMCP
from pydantic import BaseModel, Field

from keeper.infrastructure.observability import current_correlation_id
from keeper.infrastructure.request import get_mcp_surface_id
from keeper.infrastructure.slices.principal import get_mcp_principal_id
from keeper.pursuit.aggregates.pursuit import BudgetDimension, PursuitStatus, RoundOutcome
from keeper.pursuit.features.get_pursuit.handler import Handler
from keeper.pursuit.features.get_pursuit.query import GetPursuit


class PursuitRoundOutput(BaseModel):
    """One turn of the loop: what it observed, and what became of it.

    `outcome` is null while the round is open, which is what tells a
    reader a question is already outstanding.
    """

    index: int
    execution_id: UUID
    inquiry_id: UUID
    outcome: RoundOutcome | None = None
    proposal_id: UUID | None = None
    dispatched_id: UUID | None = None


class PursuitAdoptionOutput(BaseModel):
    """Work started on the pursuit's authority by a proposal adopted under it, not by a round."""

    proposal_id: UUID
    dispatched_id: UUID


class ApproverOutput(BaseModel):
    """The person a relay said approved a pursuit, by the relay's id for them."""

    issuer: str = Field(description="The identity system the subject belongs to.")
    subject: str = Field(description="The person's opaque id inside that system.")


class GetPursuitOutput(BaseModel):
    """What the tool hands back."""

    pursuit_id: UUID
    actor_id: UUID = Field(description="Who authorized it.")
    goal: str
    beamline: str
    scopes: list[str]
    places: list[str]
    compute_places: list[str]
    budget: dict[BudgetDimension, int]
    started_at: str
    status: PursuitStatus = Field(
        description=(
            "Running while it may still authorize work, Held while it waits for a "
            "person to resume or withdraw it, Stopped once it may not."
        )
    )
    approver: ApproverOutput | None = Field(
        default=None,
        description=(
            "Who a relay said approved it, when a relay started it; null when a "
            "principal started it on its own authority. A claim the relay made, "
            "not an identity this system checked."
        ),
    )
    stopped_by: UUID | None = None
    spent: dict[BudgetDimension, int] = Field(
        description=(
            "What it has consumed so far in every dimension, bounded or not, as of this call."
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
    rounds: list[PursuitRoundOutput] = Field(
        default_factory=list[PursuitRoundOutput],
        description="Every round it has opened, in the order it opened them.",
    )
    adoptions: list[PursuitAdoptionOutput] = Field(
        default_factory=list[PursuitAdoptionOutput],
        description=(
            "Every proposal adopted under it outside a round, in the order adopted. "
            "Each counts as an execution against its budget and none as a round."
        ),
    )


def register(mcp: FastMCP, *, get_handler: Callable[[], Handler]) -> None:
    """Register the tool on the given MCP server."""

    @mcp.tool(
        name="get_pursuit",
        description=(
            "Read one pursuit: its goal, the beamline and scopes it is "
            "authorized over, the places its runs may use and the compute "
            "places they may process at, its budget, what it has spent and "
            "which dimension has run out, whether it is still running, and "
            "why it is waiting if it is held. "
            "Read this before proposing inside one, because these are the "
            "limits everything inside it is checked against: a plan naming a "
            "place it does not list is refused when its round closes or when "
            "it is adopted under the pursuit. Also lists the proposals already "
            "adopted under it outside a round."
        ),
    )
    async def get_pursuit_tool(  # pyright: ignore[reportUnusedFunction]
        ctx: Context[Any, Any, Any],
        pursuit_id: UUID,
    ) -> GetPursuitOutput:
        handler = get_handler()
        reading = await handler(
            GetPursuit(pursuit_id=pursuit_id),
            principal_id=get_mcp_principal_id(ctx),
            # The tool runs inside the instrumented request that carried
            # it, so the trace context is already in scope.
            correlation_id=current_correlation_id(),
            surface_id=get_mcp_surface_id(),
        )
        pursuit = reading.pursuit
        return GetPursuitOutput(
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
                else ApproverOutput(
                    issuer=pursuit.approver.issuer, subject=pursuit.approver.subject
                )
            ),
            spent=dict(reading.spent),
            exhausted_by=reading.exhausted_by,
            held_for=pursuit.held_for,
            held_because=reading.held_because,
            rounds=[
                PursuitRoundOutput(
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
                PursuitAdoptionOutput(
                    proposal_id=adoption.proposal_id, dispatched_id=adoption.dispatched_id
                )
                for adoption in pursuit.adoptions
            ],
        )
