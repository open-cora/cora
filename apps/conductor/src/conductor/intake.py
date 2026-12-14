"""Ask the keeper for work at one beamline, take it up, walk it, and ask again.

The loop that turns this package from a library into a process. Nothing
dispatches to a conductor: the keeper writes an execution and holds it, and a
conductor is what goes looking. Four verbs in a fixed order, forever.

    take     ask for a parked walk here that is ready to be taken back,
             then hold one request open until work this can walk is
             dispatched here
    claim    say this conductor is driving it, or find out it lost
    conduct  walk it from where it got to, reporting each step as the step
             ends, and carrying the keeper's ids into the record of every
             run it opens
    repeat

## A walk that parks comes back through the same four verbs

A step whose work outlives what its seam waits for parks the walk rather
than ending it, and this loop goes straight on to ask for more: nothing
here waits for that work. The record offers the execution again once
whatever watches the far side reports the work stopped, `take` returns
it ahead of new work, the claim settles which conductor continues it, and
the walk starts after the last step reported. So continuing a parked walk
is not a mode of this loop. It is the next assignment, carrying where to
start.

## Stopping work comes in the same way, between two asks

Somebody may ask the record to stop work a parked walk is waiting on. A
conductor given a `Stopping` seam reads those requests at the top of
every turn, before it asks for work, and hands each to the engine that
ran the step. It asks the far side once per request and remembers that
in memory only: whether the far side took it can be read back from the
far side, and how the work ended reaches the record from whatever
watches it, which makes the execution ready, and the walk taken back
closes with the rest skipped. A request this conductor's engines do not
run belongs to another conductor at the beamline and is left to it. One
the far side could not be asked about is asked again next turn, and one
the engine cannot act on at all is said once and dropped.

So a request lands within one held wait at an idle beamline, and after
the walk in progress at a busy one. A walk is short beside the work that
gets handed off, which is what a request to stop is about.

## Why this is not in `conduct`

A walk is of one procedure and ends. This does not end, and between two
walks it is doing the one thing a walk must never do, which is asking for
more work. Keeping them apart is also what lets `conduct` be handed
`Reporting` rather than the whole seam: the loop holds the four verbs and
gives a walk the two it needs.

## Why it takes seams rather than building them

Nothing here imports an adapter. The loop drives whatever `Tasking` and
`Running` it is handed, so a test drives both with doubles and no
beamline, and `__main__` is the one place a concrete one is named. This
module is not core, because no procedure is composed in it, and it is
held to the core's rule anyway by
`tests/test_the_core_names_no_seam.py`: a loop that imported the HTTP
adapter would work perfectly and would be a loop only one transport could
ever use.

## One policy for everything that goes wrong

Anything raised between asking and finishing is said out loud, waited
out, and then tried again. There is deliberately no classification of
which failures are worth retrying.

A conductor is a daemon at a beamline, started by a service manager that
would restart it anyway. So exiting on a refusal it judged permanent
buys a crash loop in place of a retry loop, with the log spread over
process lifetimes instead of gathered in one. A conductor whose grant was
never made says so every few seconds until somebody fixes the grant, and
then carries on without being restarted. That is the better of the two,
and it is the whole reason this catches broadly rather than carefully.

The cost is real and worth naming: a bug in an adapter is caught by the
same arm as an unreachable keeper, and shows up as a line in a log rather
than a stack trace. What makes that tolerable is that the line carries
the exception's own type and message.

## What it does not do when a report fails mid-walk

Nothing. A `conduct` whose reporting seam raised stops the walk and never
sends its ending, so the execution stays open at the keeper. That is the
accurate record rather than a gap in one: a driver that cannot report is
a driver that has effectively died, and `seams.Tasking` says an execution
left open is exactly how that looks. Reaching for a closing call on the
way out would be asserting an orderly ending over a connection that just
proved it does not work.

## Head of line, and the one case it blocks

`take` asks for a single execution. An assignment this conductor cannot
walk, because the keeper dispatched a step kind or a scope grammar it does not
know, is not claimed and not ended, so the next `take` returns it again
and the loop backs off each time. Work dispatched after it is answered
first, because the listing is newest first, so the block clears as soon
as anything else arrives and is permanent only for work already older
than the one that cannot be walked.

Work naming a routine this engine does not have is a different case and
never reaches here: `take` says what this conductor runs and the listing
leaves such work out, so it is not returned, not claimed and not blocked
behind. It sits dispatched until something that can run it asks, and
nothing here can tell that apart from a quiet beamline. The execution
listing is where that shows, which is why it reports what each
execution needs an engine for.

Claiming it and ending it would clear the block, and is refused. There is
no way to report why: the step report carries `Broken`, which means a
seam raised, and no seam ran. Writing that would put a false account of
what happened into the permanent record to unstick a queue, which is the
trade this package refuses everywhere else.
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from conductor.claims import Ledger
from conductor.conduct import Walk, conduct
from conductor.outcomes import Broke
from conductor.seams import Citation, StopNotOfferedError

if TYPE_CHECKING:
    from collections.abc import Callable

    from conductor.outcomes import Outcome
    from conductor.seams import Assignment, Reporting, Running, Stopping, Tasking

DEFAULT_WAIT_SECONDS: Final = 30.0
"""How long one request to the keeper may be held open before it answers empty.

A bound on the socket rather than on anybody's patience. Connections held
open indefinitely die in proxies and NAT tables without telling either
end, so the request comes back empty at the ceiling and the loop opens
another. Nothing is lost in the gap: a dispatch landing there is sitting
at `Dispatched` and the next request returns it.

Under the keeper's own ceiling, which refuses a longer ask.
"""

DEFAULT_BACKOFF_SECONDS: Final = 5.0
"""How long to wait after something went wrong before asking again.

Short enough that a beamline is driving again promptly once the keeper comes
back, long enough that a conductor whose token was never granted is not
a request every millisecond for as long as nobody notices.
"""


def serve(
    tasking: Tasking,
    beamline: str,
    *,
    running: Running,
    runs: frozenset[str],
    wait: float = DEFAULT_WAIT_SECONDS,
    backoff: float = DEFAULT_BACKOFF_SECONDS,
    ledger: Ledger | None = None,
    stopping: Stopping | None = None,
    keep_going: Callable[[], bool] = lambda: True,
    pause: Callable[[float], None] = time.sleep,
    note: Callable[[str], None] = lambda message: print(message, file=sys.stderr),
) -> None:
    """Drive whatever the keeper dispatches to one beamline, until told to stop.

    `keep_going` is asked before each turn, which is how a signal handler
    stops this and how a test bounds it. It is checked rather than
    watched, so a stop lands after the walk in progress finishes rather
    than in the middle of one: a conductor that dropped a procedure
    half-walked would leave hardware wherever the last step put it.

    `runs` is every routine the seam handed in can run, and it goes
    out with each ask so that what comes back is work this conductor
    could actually walk. Required and without a default, because the two
    readings of an omitted set are everything and nothing and both are
    wrong: the first claims work it will refuse, the second refuses work
    it could drive.

    It is passed rather than asked of `running`, because a seam a walk
    calls would gain a second caller with no verb in common. What a
    deployment runs is its entrypoint's to assemble, and `Repertoire` is
    where that assembly keeps the set and the table as one fact.

    `ledger` is taken rather than made so that two conductors in one
    process share one, which is what makes a claim mean anything between
    them. One made here is right for the ordinary case of a process that
    walks one procedure at a time.

    `stopping` is what asks for handed-off work to be stopped, and a
    conductor given none never reads a request to. Passed apart from
    `running` for the reason `runs` is: a deployment's entrypoint hands
    the same `Repertoire` to both.

    `pause` and `note` are parameters because a test asserting on a
    backoff should not spend it, and because where a daemon's messages go
    is a deployment's choice. This package still has no logging, and a
    callable is the smallest thing that does not decide the question.

    Nothing here records where data went. That is read from the engine
    by whatever watches it, which needs no claim and no walk to do, and
    `seams` holds the argument for the seam this no longer has.
    """
    book = ledger if ledger is not None else Ledger()
    asked: set[tuple[str, str]] = set()
    note(f"asking for work at {beamline}")

    while keep_going():
        try:
            if stopping is not None:
                _stop_what_was_asked(tasking, beamline, runs, stopping, asked, note)
            assignment = tasking.take(beamline, runs, wait)
            if assignment is None:
                continue
            reporting = tasking.claim(assignment.execution_id)
            if reporting is None:
                note(f"{assignment.execution_id}: another conductor claimed it first")
                continue
            note(f"{assignment.execution_id}: {_beginning(assignment)}")
            walk = _walk(
                assignment,
                reporting=_SayingBreaks(reporting, execution_id=assignment.execution_id, note=note),
                running=running,
                book=book,
            )
            note(f"{assignment.execution_id}: {_tallied(walk)}")
        except Exception as problem:
            note(f"{type(problem).__name__}: {problem}")
            pause(backoff)

    note(f"stopped asking for work at {beamline}")


def _stop_what_was_asked(
    tasking: Tasking,
    beamline: str,
    runs: frozenset[str],
    stopping: Stopping,
    asked: set[tuple[str, str]],
    note: Callable[[str], None],
) -> None:
    """Hand each new request to stop work at this beamline to the engine that ran it.

    A far side that could not be asked raises out of here, into the
    loop's one policy, and the request is asked again next turn because
    it was not remembered. The module docstring holds the rest.
    """
    for cancel in tasking.cancellations(beamline):
        request = (cancel.execution_id, cancel.step_id)
        if request in asked or cancel.routine not in runs:
            continue
        try:
            stopping.stop(cancel.routine, cancel.reference)
        except StopNotOfferedError as refused:
            note(f"{cancel.execution_id}: {refused}")
        else:
            note(f"{cancel.execution_id}: asked for {cancel.reference} to be stopped")
        asked.add(request)


@dataclass(frozen=True, slots=True)
class _SayingBreaks:
    """Reporting that says a broken step's message before it reports the step.

    The keeper is told the class name of what a seam raised and nothing
    more, so the message has this log to go to or nowhere. Said before the
    report rather than from the tally afterwards, because the tally exists
    only once the walk returns, and a report that fails ends the walk first:
    the message of the step that broke would go with it.
    """

    reporting: Reporting
    execution_id: str
    note: Callable[[str], None]

    def step_ended(self, index: int, outcome: Outcome) -> None:
        """Say what a broken step's seam raised, then report the step."""
        if isinstance(outcome, Broke):
            raised = f"{outcome.cause}: {outcome.message}"
            self.note(f"{self.execution_id}: step {index} broke: {raised}")
        self.reporting.step_ended(index, outcome)

    def walk_ended(self) -> None:
        """Pass the ending on."""
        self.reporting.walk_ended()

    def walk_parked(self) -> None:
        """Pass the parking on."""
        self.reporting.walk_parked()


def _walk(
    assignment: Assignment,
    *,
    reporting: Reporting,
    running: Running,
    book: Ledger,
) -> Walk:
    """Walk one assignment, reporting against the execution it names.

    The reporting is the one the claim handed back, so it is already
    bound to the execution that claim won and there is nothing here
    that could bind it to another.

    The citations are built here, from two facts. An assignment's
    `step_ids` are index-aligned with its procedure's steps, so pairing
    each with the execution id is what gives every run the two ids it
    carries into the engine's record. `conduct` refuses a list of the
    wrong length rather than zipping to the shorter one.

    Where the walk starts, and whether it begins stopped, are the
    assignment's to say, because only the record knows how far an
    earlier walk of the same execution got.
    """
    return conduct(
        assignment.procedure,
        running=running,
        ledger=book,
        reporting=reporting,
        cites=[
            Citation(execution_id=assignment.execution_id, step_id=step_id)
            for step_id in assignment.step_ids
        ],
        start=assignment.start,
        stopped=assignment.stopped,
    )


def _beginning(assignment: Assignment) -> str:
    """What this walk is about to do, in one line, for whoever is reading the log."""
    name = assignment.procedure.name
    if not assignment.start:
        return f"walking {name}"
    if assignment.stopped:
        return f"closing {name}: the work step {assignment.start - 1} handed off did not complete"
    return f"continuing {name} from step {assignment.start}"


def _tallied(walk: Walk) -> str:
    """How a walk went, in one line, for whoever is reading the log.

    A second account of what the keeper already has, and only for a person. The
    reports went out step by step as the walk happened, so this is the
    copy that may be lost without losing anything.
    """
    tallied = ", ".join(f"{name} {count}" for name, count in sorted(walk.tally().items()))
    if walk.parked:
        return f"{tallied}, parked until the work it handed off stops"
    return tallied or "nothing left to walk"


__all__ = ["DEFAULT_BACKOFF_SECONDS", "DEFAULT_WAIT_SECONDS", "serve"]
