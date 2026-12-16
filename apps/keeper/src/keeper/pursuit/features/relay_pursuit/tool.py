"""MCP door for relaying a pursuit.

The same handler the HTTP route uses, fetched per call so it sees the
bundle the lifespan wired rather than whatever existed at registration.

The approver arrives as two plain arguments, the identity system and the
person's id in it, because a relay knows both and nothing else about the
person, and two strings are what every kind of relay can supply.

No idempotency key. MCP has no client-supplied retry tag to carry one, so
the wrapped handler is called with None and behaves as the bare one.
"""

from collections.abc import Callable, Mapping
from typing import Any
from uuid import UUID

from mcp.server.fastmcp import Context, FastMCP
from pydantic import BaseModel

from keeper.infrastructure.observability import current_correlation_id
from keeper.infrastructure.request import get_mcp_surface_id
from keeper.infrastructure.slices.principal import get_mcp_principal_id
from keeper.pursuit.aggregates.pursuit import (
    Approver,
    Budget,
    BudgetDimension,
    PursuitBeamline,
    PursuitGoal,
)
from keeper.pursuit.features.relay_pursuit.command import RelayPursuit
from keeper.pursuit.features.relay_pursuit.handler import IdempotentHandler


class RelayPursuitOutput(BaseModel):
    """What the tool hands back."""

    pursuit_id: UUID


def register(mcp: FastMCP, *, get_handler: Callable[[], IdempotentHandler]) -> None:
    """Register the tool on the given MCP server."""

    @mcp.tool(
        name="relay_pursuit",
        description=(
            "Start a pursuit a person approved somewhere this system cannot see, "
            "as the relay that heard them: the same goal, beamline, scopes, places, "
            "compute places and budget start_pursuit takes, plus approver_issuer, "
            "the identity system the person is known by, and approver_subject, "
            "their id in it. The record names this relay as the pursuit's actor and "
            "the person as whose approval it carried. Refused when the budget leaves "
            "out or exceeds any dimension the deployment's ceiling caps; a pursuit "
            "wider than that has to be started by somebody on the beamline's own "
            "authority with start_pursuit."
        ),
    )
    async def relay_pursuit_tool(  # pyright: ignore[reportUnusedFunction]
        ctx: Context[Any, Any, Any],
        goal: str,
        beamline: str,
        scopes: list[str],
        budget: Mapping[BudgetDimension, int],
        approver_issuer: str,
        approver_subject: str,
        places: list[str] | None = None,
        compute_places: list[str] | None = None,
    ) -> RelayPursuitOutput:
        handler = get_handler()
        pursuit_id = await handler(
            RelayPursuit(
                goal=PursuitGoal(goal),
                beamline=PursuitBeamline(beamline),
                scopes=tuple(scopes),
                budget=Budget(dict(budget)),
                places=tuple(places or ()),
                compute_places=tuple(compute_places or ()),
                approver=Approver(issuer=approver_issuer, subject=approver_subject),
            ),
            principal_id=get_mcp_principal_id(ctx),
            # The tool runs inside the instrumented request that carried
            # it, so the trace context is already in scope.
            correlation_id=current_correlation_id(),
            surface_id=get_mcp_surface_id(),
        )
        return RelayPursuitOutput(pursuit_id=pursuit_id)
