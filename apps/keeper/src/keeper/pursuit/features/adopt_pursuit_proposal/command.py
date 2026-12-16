"""The intent: start this advice as work, on this pursuit's authority."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class AdoptPursuitProposal:
    """Adopt this proposal under this pursuit.

    Two fields, and neither is a beamline or a device. Those are the two
    facts a proposal underdetermines and the two a person already stated
    when they approved the pursuit, so they are read off the pursuit and a
    caller has no way to supply its own. That is the difference from
    adopting outside a pursuit, where the caller states both every time
    because nobody else has.

    This is how work a pursuit did not ask a thinker about is still bounded
    by it. An agent that makes its own proposals adopts them here, and the
    pursuit checks what it checks when a round closes on a proposal: that it
    is running, that its budget has room, and that every run stays inside
    its places.

    **There is no `occurred_at`.** Adopting is an act performed here, so the
    moment this system acts is the moment it happened. R8, makes side.
    """

    pursuit_id: UUID
    proposal_id: UUID


__all__ = ["AdoptPursuitProposal"]
