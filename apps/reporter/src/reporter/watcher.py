"""The polling profile: ask the record what is unaccounted for, and account for it.

    python -m reporter --config <the reporter's toml> --watch globus-transfer

One of the two kinds of process `python -m reporter` runs. The other is
handed an engine's deliveries by the engine running beside it; this one asks
services that have been holding work since something else submitted it.
They are one program and two process types rather than two programs,
because they write the same account to the same keeper as the same
principal, and they are two processes rather than one because they fail
differently. A feed that is down loses what its engine said meanwhile, for
good. A polling process that is down catches up when it comes back, with
nothing lost, so nothing it does should be able to take a feed down with it.

This module is the loop and nothing that chooses what it talks to.
`reporter.__main__` builds the record, the far sides and custody and hands
them over, which is what keeps this in the core: it imports the standard
library and its siblings, and names a Protocol wherever it needs a service.

## What a pass is

Every handover the record is still owed an account of, asked after once.
Work still going is left alone and comes round again next pass, which
for a reconstruction is most passes. The record answers from its own
log, read onward from where the last pass stopped, so a pass that finds
nothing costs one read of it.

Each handover is resolved on its own. One that raises does not stop the
pass, because the far sides are independent and a service being down is
not a reason to stop accounting for work held by the other.

## Where finished work left data

With custody handed in, each pass also records where each finished
collect's scan landed, the dataset each finished process wrote at its
output folder, and then every dataset a finished move carried at the
place it reached. Scans and outputs go first, so a move that finished in
the same pass as the step before it carries what that step wrote. It
looks back over the newest ended and parked executions the record
follows, and `reporter.placing` holds the rules for where a scan landed
and what counts as carried. Off unless asked, because it writes to
custody and the deployment's keeper has to grant that first.

## What it does not do

It does not cancel anything, and it does not retry. A reference nothing
recognises is logged and left: it is either work submitted before this
was deployed, or a service this deployment was not told about, and
guessing which by acting on it would be worse than saying so.
"""

from __future__ import annotations

import signal
import sys
import time
from typing import TYPE_CHECKING

from reporter.placing import record_arrivals, record_outputs, record_placements
from reporter.watching import AlreadyTold, Resolved, StillGoing, UnknownWorkError, resolve

if TYPE_CHECKING:
    from collections.abc import Sequence
    from types import FrameType

    from reporter.placing import Arrivals, Outputs, Placements, Placing
    from reporter.seams import Reporting
    from reporter.watching import Handover, Tracking, Watching

ORIGIN = "watcher"
"""What the record is told made these reports.

Its own word rather than the one the feed uses, because the two learn from
different places and a record that called them the same thing would lose
which.
"""

DEFAULT_PAUSE_SECONDS = 60.0
"""How long to wait between passes when nothing says otherwise.

A minute. What this waits for is work measured in hours, so a shorter
pause spends requests to learn nothing. A pass that finds an ending a
minute late costs nothing: the record is being completed after the fact
either way.
"""

ACCOUNTING: str = "accounting for work handed off"
PASS_FAILED: str = "pass failed"
"""What the first line of a working process says, and what a failed pass says.

The installer reads the journal for both to decide whether an install
worked, so they are named here once rather than spelled twice.
"""


def stop_on_termination(stopping: list[bool]) -> None:
    """Finish the pass in hand, then stop.

    A watcher killed mid-pass loses nothing, because every report it
    makes is one the next pass would make again. Draining anyway keeps
    the log readable: a run that stops between handovers says so, and
    one cut in half looks like a crash.
    """

    def handler(_signal: int, _frame: FrameType | None) -> None:
        stopping[0] = True

    for caught in (signal.SIGTERM, signal.SIGINT):
        signal.signal(caught, handler)


def watch_once(
    tracking: Tracking,
    watching: Watching,
    reporting: Reporting,
    said: set[str] | None = None,
) -> tuple[int, int]:
    """One pass. Returns how many were accounted for and how many were asked about.

    `said` holds the lines already printed by earlier passes of the same
    process, so a handover nothing here recognises is said once rather than
    on every pass it stays handed off.
    """
    handovers = tracking.handovers()
    accounted = 0
    for handover in handovers:
        if _account_for(watching, reporting, handover, set() if said is None else said):
            accounted += 1
    return accounted, len(handovers)


def place_once(tracking: Tracking, placing: Placing) -> tuple[Placements, Outputs, Arrivals]:
    """One pass over finished work: where scans landed, what processes wrote, where moves went."""
    finished = tracking.finished()
    placements = record_placements(finished.collects, placing)
    outputs = record_outputs(finished.outputs, placing)
    arrivals = record_arrivals(finished.moves, placing, placements.unfiled, finished.once_held)
    return placements, outputs, arrivals


def _say_placements(placements: Placements, said: set[str]) -> None:
    """Report what a pass recorded, and each collect it could not place once per process.

    A collect with nothing filed against it is said because a scan that is
    never filed is never placed either, and a later move of its folder will
    find nothing. A first pass meeting a scan its feed has not filed yet
    says it too, once.
    """
    if placements.recorded:
        print(
            f"recorded {placements.recorded} scans at their places over "
            f"{placements.collects} finished collects"
        )
    for collect in placements.unfiled:
        line = (
            f"{collect.step_id}: collected into {collect.place}:{collect.path} "
            "and custody holds nothing filed against it"
        )
        if line not in said:
            said.add(line)
            print(line)
    for collect, where in placements.misplaced:
        line = (
            f"{collect.step_id}: collected into {collect.place}:{collect.path} "
            f"and filed at {where}, which names no one file in that folder"
        )
        if line not in said:
            said.add(line)
            print(line, file=sys.stderr)
    for collect, refused in placements.failed:
        line = f"{collect.step_id}: scan not placed: {refused}"
        if line not in said:
            said.add(line)
            print(line, file=sys.stderr)


def _say_outputs(outputs: Outputs, said: set[str]) -> None:
    """Report what a pass recorded, and each refusal once per process, as arrivals are."""
    if outputs.recorded:
        print(f"recorded {outputs.recorded} outputs over {outputs.processes} finished processes")
    for output, refused in outputs.failed:
        line = f"{output.step_id}: output not recorded: {refused}"
        if line not in said:
            said.add(line)
            print(line, file=sys.stderr)


def _say_arrivals(arrivals: Arrivals, said: set[str]) -> None:
    """Report what a pass recorded, and each entered, waiting or refused move once per process.

    The same moves come round every pass, so a move still waiting would
    otherwise be reported every minute for as long as it stays among the
    executions a pass reads.
    """
    if arrivals.recorded:
        print(f"recorded {arrivals.recorded} arrivals over {arrivals.moves} finished moves")
    for move in arrivals.entered:
        line = (
            f"{move.step_id}: moved {move.origin}:{move.path}, which custody held nothing at, "
            "so it entered custody at that step"
        )
        if line not in said:
            said.add(line)
            print(line)
    for move in arrivals.waiting:
        line = (
            f"{move.step_id}: moved {move.origin}:{move.path} before the scan collected "
            "there was filed, so it waits for that filing"
        )
        if line not in said:
            said.add(line)
            print(line)
    for move, refused in arrivals.failed:
        line = f"{move.step_id}: arrival not recorded: {refused}"
        if line not in said:
            said.add(line)
            print(line, file=sys.stderr)


def _account_for(
    watching: Watching, reporting: Reporting, handover: Handover, said: set[str]
) -> bool:
    """Ask after one handover, and say whether the record gained anything.

    A reference nothing here recognises is the ordinary answer on a
    poller asking one service of several: work handed to another service
    stays among the handovers until the poller that follows it reports the
    ending, which for a large transfer is most of an hour. So it is said
    once per process, as a waiting move is.
    """
    try:
        outcome = resolve(watching, reporting, handover, origin=ORIGIN)
    except UnknownWorkError:
        line = f"{handover.reference}: nothing asked recognises this"
        if line not in said:
            said.add(line)
            print(line, file=sys.stderr)
        return False
    except Exception as refused:
        print(f"{handover.reference}: {refused}", file=sys.stderr)
        return False

    match outcome:
        case Resolved(reference=reference, report=report):
            print(f"{reference}: {report}")
            return True
        case AlreadyTold() | StillGoing():
            return False
    return False


def serve(
    tracking: Tracking,
    watching: Watching,
    reporting: Reporting,
    placing: Placing | None,
    *,
    pause: float,
    where: str,
    asking: Sequence[str],
    stopping: list[bool],
) -> int:
    """Pass after pass, until `stopping` holds True. Returns a shell exit status.

    `stopping` is a one-element list rather than an event, so a signal
    handler can set it and a test can set it from inside a pass; see
    `stop_on_termination`.
    """
    said: set[str] = set()
    print(f"{ACCOUNTING} at {where}, asking {', '.join(asking)}")
    if placing is not None:
        print("and recording where finished scans landed, what processes wrote and moves carried")
    while not stopping[0]:
        try:
            accounted, asked = watch_once(tracking, watching, reporting, said)
        except Exception as failed:
            print(f"{PASS_FAILED}: {failed}", file=sys.stderr)
        else:
            if asked:
                print(f"asked after {asked}, accounted for {accounted}")
        if placing is not None:
            try:
                placements, outputs, arrivals = place_once(tracking, placing)
            except Exception as placing_failed:
                print(f"placing failed: {placing_failed}", file=sys.stderr)
            else:
                _say_placements(placements, said)
                _say_outputs(outputs, said)
                _say_arrivals(arrivals, said)
        _wait(pause, stopping)

    print("stopped accounting for handed-off work", file=sys.stderr)
    return 0


def _wait(pause: float, stopping: list[bool]) -> None:
    """Sleep in slices, so a signal is noticed without waiting out the pause."""
    slept = 0.0
    while slept < pause and not stopping[0]:
        time.sleep(min(1.0, pause - slept))
        slept += 1.0


__all__ = [
    "ACCOUNTING",
    "DEFAULT_PAUSE_SECONDS",
    "ORIGIN",
    "PASS_FAILED",
    "place_once",
    "serve",
    "stop_on_termination",
    "watch_once",
]
