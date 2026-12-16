"""The adopt_pursuit_proposal slice, re-exported so callers read `.bind`."""

from keeper.pursuit.features.adopt_pursuit_proposal.command import AdoptPursuitProposal
from keeper.pursuit.features.adopt_pursuit_proposal.decider import decide
from keeper.pursuit.features.adopt_pursuit_proposal.handler import Handler, bind
from keeper.pursuit.features.adopt_pursuit_proposal.route import router

__all__ = ["AdoptPursuitProposal", "Handler", "bind", "decide", "router"]
