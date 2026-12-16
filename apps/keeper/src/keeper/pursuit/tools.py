"""Register the Pursuit MCP tools on the shared server.

`get_handlers` is called per tool call, not at registration, so a tool
always reaches the bundle the lifespan wired rather than one captured
before startup finished.

Every slice's tool is here, including the one that hands out a standing
permission and the one that puts a held loop back to work, and that is
worth stating rather than leaving to be noticed.

An agent can start a pursuit. The alternative would be an HTTP-only
genesis, and it was rejected: a surface a person can reach and an agent
cannot is a surface that gets worked around, and the check that matters is
Authority's rather than which door the call came through. What keeps this
safe is not the door. It is that a budget cannot be raised, a scope cannot
be widened, and every refusal is written down beside the pursuit that
caused it.
"""

from collections.abc import Callable

from mcp.server.fastmcp import FastMCP

from keeper.pursuit.features.adopt_pursuit_proposal import tool as adopt_pursuit_proposal_tool
from keeper.pursuit.features.charge_pursuit import tool as charge_pursuit_tool
from keeper.pursuit.features.close_pursuit_round import tool as close_pursuit_round_tool
from keeper.pursuit.features.get_pursuit import tool as get_pursuit_tool
from keeper.pursuit.features.list_pursuits import tool as list_pursuits_tool
from keeper.pursuit.features.open_pursuit_round import tool as open_pursuit_round_tool
from keeper.pursuit.features.relay_pursuit import tool as relay_pursuit_tool
from keeper.pursuit.features.resume_pursuit import tool as resume_pursuit_tool
from keeper.pursuit.features.start_pursuit import tool as start_pursuit_tool
from keeper.pursuit.features.withdraw_pursuit import tool as withdraw_pursuit_tool
from keeper.pursuit.wire import PursuitHandlers


def register_pursuit_tools(
    mcp: FastMCP,
    *,
    get_handlers: Callable[[], PursuitHandlers],
) -> None:
    """Register every Pursuit slice's MCP tool."""
    start_pursuit_tool.register(
        mcp,
        get_handler=lambda: get_handlers().start_pursuit,
    )
    relay_pursuit_tool.register(
        mcp,
        get_handler=lambda: get_handlers().relay_pursuit,
    )
    open_pursuit_round_tool.register(
        mcp,
        get_handler=lambda: get_handlers().open_pursuit_round,
    )
    close_pursuit_round_tool.register(
        mcp,
        get_handler=lambda: get_handlers().close_pursuit_round,
    )
    adopt_pursuit_proposal_tool.register(
        mcp,
        get_handler=lambda: get_handlers().adopt_pursuit_proposal,
    )
    charge_pursuit_tool.register(
        mcp,
        get_handler=lambda: get_handlers().charge_pursuit,
    )
    resume_pursuit_tool.register(
        mcp,
        get_handler=lambda: get_handlers().resume_pursuit,
    )
    withdraw_pursuit_tool.register(
        mcp,
        get_handler=lambda: get_handlers().withdraw_pursuit,
    )
    get_pursuit_tool.register(
        mcp,
        get_handler=lambda: get_handlers().get_pursuit,
    )
    list_pursuits_tool.register(
        mcp,
        get_handler=lambda: get_handlers().list_pursuits,
    )


__all__ = ["register_pursuit_tools"]
