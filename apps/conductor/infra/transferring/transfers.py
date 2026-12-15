"""A transfer engine that moves data with Globus, for the facility that runs it.

`conductor.adapters.globus_move` declares what it needs of a transfer
service and imports nothing, so something has to be the thing that
actually speaks to one. This is that, and it lives here rather than in
the package for the reason every profile does: it depends on a service
one facility happens to use, and three of the four beamlines this system
serves will never move a byte through it.

`run.profile` names `transfers:mover`, and the entrypoint imports it before
it reads anything else, so a deployment that cannot import this stops at
startup rather than at the first move.

## One builder, for moving between places

`mover` builds `GlobusMove`, which is given places and routes rather than
one pair of collections, so one engine serves every hop and the routine
it answers to is `move` whichever way the data goes. It reads two
settings: `CORA_MOVE_PLACES`, each place as name=collection:root, and
`CORA_MOVE_ROUTES`, each move it may make as from>to. Both are a
deployment's facts, because a procedure able to name its own endpoints
could move a beamline's data anywhere while reading like any other step.

It replaced two builders, one per direction, each bound to one pair of
collections through a family of variables of its own.

## A credential, and not a setting

`alcf_tokens` holds the facility's Globus tokens and hands back an
authorizer that refreshes, which is what a process running for weeks
needs and what a client built once at startup could not do: an access
token outlives a command and does not outlive a service.

Building the authorizer reads a token store from disk. Doing it per move
would read that file on every step of every procedure, and the authorizer
already refreshes on its own, so it is built once, with the engine.

## What this does not do

It does not retry. A move the service refuses is reported as refused,
and one still running when the bound expires is handed off, and both of
those are decisions the engine seam already makes. Something here that
tried again would be a second policy competing with the walk's.

A question the service could not answer, a dropped connection or an
error from the API, is raised as `NoAnswerError` and not as the SDK's
own error, and asking again is the adapter's policy rather than one
here. The message names the task and the type of error and not the SDK's
text, which carries the service's addresses.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final

from alcf_tokens.auth import get_service_authorizer
from globus_sdk import GlobusError, TransferClient, TransferData

from conductor.adapters.globus_move import (
    FAILED,
    SUCCEEDED,
    GlobusMove,
    Item,
    Places,
)
from conductor.seams import (
    ACCESS_REFUSED,
    INPUT_UNUSABLE,
    PLACE_UNAVAILABLE,
    NoAnswerError,
    Said,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


MOVE_PLACES: Final = "CORA_MOVE_PLACES"
"""Where each place a mover knows leads, as name=collection:root, whitespace separated."""

MOVE_ROUTES: Final = "CORA_MOVE_ROUTES"
"""Which moves a mover may make, as from>to, whitespace separated."""

MOVE_ROUTINE: Final = "CORA_MOVE_ROUTINE"
MOVE_SETTLE: Final = "CORA_MOVE_SETTLE_SECONDS"
DEFAULT_MOVE_ROUTINE: Final = "move"
"""The routine a mover answers to, which is the operation's name in the facility register."""

DEFAULT_SETTLE_SECONDS: Final = 600.0
"""How long a walk waits before handing a transfer off.

Ten minutes. Long enough that a small file finishes inside it and the
record carries one step rather than a step and a resolution, short enough
that a large one does not hold a claim for an afternoon. Nothing is lost
by guessing low: a handoff is an outcome rather than a failure.
"""

SYNC_LEVEL: Final = "checksum"
"""How Transfer decides whether a file the destination already holds is sent again.

By checksum, so a file there with the same contents is skipped and one
whose contents differ is replaced. Unset, Transfer rewrites every file
whatever is there, and a move re-dispatched for the same scan rewrites
raw data a pipeline may be reading.

The other three levels each fail in a way a raw data folder notices.
Exists keeps whatever is there, so a partial copy left by a transfer
that died is never repaired and a move reports success over it. Size
calls two files of one length the same, which a configuration file
edited in place can be. Mtime compares modification times, and this
profile does not preserve them, so every copy is newer than its source
and a changed source would never be sent.

A checksum reads both ends of each file that already exists, and costs
nothing for a file that does not. A replaced file and a file sent for
the first time are both counted as transferred by the task, which is
where to look for which it was: the reference the record carries is
that task's id.

Each file that is sent is also checksummed at both ends once it lands,
and sent again if the two differ, which Transfer does only when asked:
the first move at a beamline went out unasked and was not verified. It
is a second read of every file, which for a raw scan of hundreds of
gigabytes is real time, and it is paid because a corrupt copy in a raw
data folder is read by a pipeline as data.
"""

SERVICE: Final = "globus-transfer"
"""Which of the facility's stored tokens this asks for."""

HOPELESS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "FILE_NOT_FOUND": INPUT_UNUSABLE,
        "PERMISSION_DENIED": ACCESS_REFUSED,
        "NO_CREDENTIALS": ACCESS_REFUSED,
        "EXPIRED_CREDENTIALS": ACCESS_REFUSED,
        "AUTHENTICATION_FAILED": ACCESS_REFUSED,
        "ENDPOINT_NOT_FOUND": PLACE_UNAVAILABLE,
        "QUOTA_EXCEEDED": PLACE_UNAVAILABLE,
        "SUBJECT_ALT_NAME_MISMATCH": PLACE_UNAVAILABLE,
    }
)
"""Faults that waiting will not cure, so the walk stops waiting, each with its kind.

Transfer retries everything until the task's deadline, which is a day
after it was asked for, and a missing file is retried exactly as
patiently as a busy endpoint. The ones here cannot come right on their
own: the file is absent, or this identity may not read it.

What is deliberately absent is as considered as what is here.
CONNECTION_FAILED, ENDPOINT_TOO_BUSY and a paused endpoint are all
states a transfer recovers from, and treating them as failures would
turn a slow afternoon into a procedure that refused.

Each is mapped to the kind of failure it is, which is what the next round
of a plan can act on. A missing file is input that is not there, so the
step that should have produced it is where to look. A refused permission
or a credential that does not work is access, which no plan grants. A
collection that does not exist, is full, or answers with a certificate
for another name is a place that cannot take the data, though the fault
does not say which end of the move it is.

A task reported failed this way is still running at the service until
its deadline. Nothing here cancels it for that, for the reason the
adapter gives: a walk's verdict is a fact about this process and not
about the work. A deployment that wants them reaped does it from outside.

What does cancel a task is somebody asking the record to stop the work a
step handed off, which reaches this through `cancel`. The service marks
a cancelled task failed, so a watcher reports the step failed rather
than aborted, and the walk taken back closes the same way either way.
"""


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(
            f"{name} is not set, so this transfer engine does not know where to move "
            "anything. The run env file sets it."
        )
    return value


@dataclass(frozen=True, slots=True)
class GlobusTransfers:
    """Submitting a move and asking after it, over the Globus Transfer API.

    The two methods `Transferring` declares and the one `Cancelling` does,
    and nothing else. Every item
    of one step goes out as a single task, so one step is one reference
    and a watcher resolving it later has one thing to ask about. Every
    task is sent at `SYNC_LEVEL`, which is how this keeps the promise
    `Transferring` makes about a file the destination already holds.
    """

    client: TransferClient

    def submit(
        self,
        *,
        source: str,
        destination: str,
        items: Sequence[Item],
        label: str | None,
    ) -> str:
        data = TransferData(
            source_endpoint=source,
            destination_endpoint=destination,
            label=label,
            sync_level=SYNC_LEVEL,
            verify_checksum=True,
        )
        for item in items:
            if item.recursive:
                data.add_item(item.source_path, item.destination_path, recursive=True)
            else:
                data.add_item(item.source_path, item.destination_path)
        submitted: Any = self.client.submit_transfer(data)
        return str(submitted["task_id"])

    def cancel(self, reference: str) -> None:
        """Ask Transfer to cancel the task, which it answers before the task has stopped."""
        try:
            self.client.cancel_task(reference)
        except GlobusError as unanswered:
            raise NoAnswerError(
                f"Transfer could not be asked to cancel {reference}: {type(unanswered).__name__}"
            ) from unanswered

    def state(self, reference: str) -> Said:
        """What Transfer says, with a fault it will never recover from read as a failure.

        The status alone is not enough, and that is measured rather than
        assumed. A transfer whose source file does not exist sits in
        ACTIVE for a whole day, accumulating faults, retrying something
        that cannot work, with the reason only in `nice_status`. An
        engine told only the status waits out its bound and hands the
        work off, so a broken transfer and a large one end the same way
        and the record never says which happened.

        Which faults are worth waiting through is service knowledge, so
        the list is here rather than in the adapter.

        A task the service itself failed has no fault to read, because a
        finished task's `nice_status` is blank. It names the event it
        ended on in `fatal_error` instead, and that code is read through
        the same table, so a code nobody has classified fails with no kind.
        """
        try:
            task: Any = self.client.get_task(reference)
        except GlobusError as unanswered:
            raise NoAnswerError(
                f"Transfer could not be asked about {reference}: {type(unanswered).__name__}"
            ) from unanswered
        status = str(task["status"])
        fault = str(task.get("nice_status") or "")

        if status == FAILED:
            code = _fatal(task)
            return Said(FAILED, code or _described(task, fault), HOPELESS.get(code, ""))
        if status == SUCCEEDED:
            return Said(status, _described(task, fault))
        if fault in HOPELESS:
            return Said(FAILED, f"{fault} after {task.get('faults')} attempts", HOPELESS[fault])
        return Said(status, fault)


def _fatal(task: Any) -> str:
    """The code of the event a failed task ended on, or nothing if the service gave none."""
    error = task.get("fatal_error")
    if not isinstance(error, dict):
        return ""
    return str(error.get("code") or "")


def _described(task: Any, fault: str) -> str:
    """What a task says about itself beside its status, when it says anything."""
    return fault or str(task.get("nice_status_short_description") or "")


def mover() -> GlobusMove:
    """Build the engine that moves data between the places a deployment names.

    The places and routes are read before the token store, so a deployment
    that wrote one wrong is refused at startup with the setting named,
    rather than after a credential was read for an engine that cannot run.
    """
    places = Places.parse(_required(MOVE_PLACES), _required(MOVE_ROUTES))
    settle = os.environ.get(MOVE_SETTLE, "").strip()
    return GlobusMove(
        transfers=GlobusTransfers(
            client=TransferClient(authorizer=get_service_authorizer(SERVICE))
        ),
        routines=frozenset({os.environ.get(MOVE_ROUTINE, "").strip() or DEFAULT_MOVE_ROUTINE}),
        places=places,
        settle_timeout=float(settle) if settle else DEFAULT_SETTLE_SECONDS,
    )
