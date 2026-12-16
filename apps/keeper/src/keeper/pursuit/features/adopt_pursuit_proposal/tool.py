"""MCP door for adopting a proposal under a pursuit.

The same handler the HTTP route uses, fetched per call so it sees the
bundle the lifespan wired rather than whatever existed at registration.

This is the tool an agent starts work with once a person has approved a
pursuit for it. It takes no beamline and no devices, which is the point:
both are the pursuit's, and an agent holding this tool and not the bare
adoption cannot start work outside what was approved.

No idempotency key, and none is wanted: the proposal is no longer open
after the first adoption, so a retry is refused rather than run twice.
"""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from mcp.server.fastmcp import Context, FastMCP
from pydantic import BaseModel

from keeper.infrastructure.observability import current_correlation_id
from keeper.infrastructure.request import get_mcp_surface_id
from keeper.infrastructure.slices.principal import get_mcp_principal_id
from keeper.pursuit.features.adopt_pursuit_proposal.command import AdoptPursuitProposal
from keeper.pursuit.features.adopt_pursuit_proposal.handler import Handler


class AdoptPursuitProposalOutput(BaseModel):
    """The execution the adoption dispatched, beside the two ids it was given."""

    pursuit_id: UUID
    proposal_id: UUID
    execution_id: UUID


def register(mcp: FastMCP, *, get_handler: Callable[[], Handler]) -> None:
    """Register the tool on the given MCP server."""

    @mcp.tool(
        name="adopt_pursuit_proposal",
        description=(
            "Adopt an open proposal on a pursuit's authority: compose its runs at the "
            "pursuit's beamline over the pursuit's scopes and dispatch them as one "
            "execution, which counts against the pursuit's budget as one execution and "
            "no round. Returns the execution. There is no beamline or scopes to pass; "
            "both are the pursuit's. Refused if the pursuit is held or stopped, has spent "
            "any budget dimension, or does not authorize a place or compute place a run "
            "names, if a run is of an operation whose place use nobody has declared, and "
            "if the proposal is no longer open."
        ),
    )
    async def adopt_pursuit_proposal_tool(  # pyright: ignore[reportUnusedFunction]
        ctx: Context[Any, Any, Any],
        pursuit_id: UUID,
        proposal_id: UUID,
    ) -> AdoptPursuitProposalOutput:
        handler = get_handler()
        execution_id = await handler(
            AdoptPursuitProposal(pursuit_id=pursuit_id, proposal_id=proposal_id),
            principal_id=get_mcp_principal_id(ctx),
            # The tool runs inside the instrumented request that carried
            # it, so the trace context is already in scope.
            correlation_id=current_correlation_id(),
            surface_id=get_mcp_surface_id(),
        )
        return AdoptPursuitProposalOutput(
            pursuit_id=pursuit_id, proposal_id=proposal_id, execution_id=execution_id
        )
