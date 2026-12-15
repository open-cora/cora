"""MCP door for asking to cancel a step.

The same handler the HTTP route uses. The handler is fetched per call
rather than at registration, so it sees the bundle the lifespan wired
rather than whatever existed when the server was built.
"""

from collections.abc import Callable
from typing import Any
from uuid import UUID

from mcp.server.fastmcp import Context, FastMCP
from pydantic import BaseModel

from keeper.execution.features.request_execution_cancellation.command import (
    RequestExecutionCancellation,
)
from keeper.execution.features.request_execution_cancellation.handler import Handler
from keeper.infrastructure.observability import current_correlation_id
from keeper.infrastructure.request import get_mcp_surface_id
from keeper.infrastructure.slices.principal import get_mcp_principal_id


class RequestExecutionCancellationOutput(BaseModel):
    """The step a cancel was asked for, echoed so a caller chaining tools can carry it."""

    execution_id: UUID
    step_id: UUID


def register(mcp: FastMCP, *, get_handler: Callable[[], Handler]) -> None:
    """Register the tool on the given MCP server."""

    @mcp.tool(
        name="request_execution_cancellation",
        description=(
            "Ask for the work a parked execution's step handed off, such as a batch job or a "
            "transfer still running elsewhere, to be stopped. Records the request; the "
            "conductor holding that work passes it on to the service, and the step's engine "
            "state becomes Aborted once the service has stopped it."
        ),
    )
    async def request_execution_cancellation_tool(  # pyright: ignore[reportUnusedFunction]
        ctx: Context[Any, Any, Any],
        execution_id: UUID,
        step_id: UUID,
    ) -> RequestExecutionCancellationOutput:
        handler = get_handler()
        await handler(
            RequestExecutionCancellation(execution_id=execution_id, step_id=step_id),
            principal_id=get_mcp_principal_id(ctx),
            # The tool runs inside the instrumented request that carried
            # it, so the trace context is already in scope.
            correlation_id=current_correlation_id(),
            surface_id=get_mcp_surface_id(),
        )
        return RequestExecutionCancellationOutput(execution_id=execution_id, step_id=step_id)
