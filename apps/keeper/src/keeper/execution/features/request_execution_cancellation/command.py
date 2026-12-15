"""The intent: ask for the work a parked execution's step handed off to be stopped."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class RequestExecutionCancellation:
    """Ask for the work this step handed off to be stopped.

    Cancel, and not abort. Abort is an engine's word for a run something
    outside it stopped, and it is the word the engine report uses once
    the stopping has happened. This is the asking, which a driver acts on
    and which may not take: the work can finish before the service is
    told.

    `step_id` names the step, as an engine report names one, and it must
    be the step the execution is parked at. Naming it rather than letting
    the record say which is what keeps a request meant for one handoff
    off a later one.

    No `occurred_at`. A request is made here, on this system's clock,
    where a park or an ending reports something a driver did on its own.
    """

    execution_id: UUID
    step_id: UUID


__all__ = ["RequestExecutionCancellation"]
