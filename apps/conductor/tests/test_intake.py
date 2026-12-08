"""What the loop does with what the keeper hands it, and what keeps it alive.

Every seam here is a double and nothing sleeps. The loop's own clock is a
parameter for that reason: a test asserting that a failure costs a backoff
should not be the thing that spends it.

A turn is one pass: ask, maybe claim, maybe walk. `_turns` bounds the loop
the way a signal handler would, which is the only way a `serve` ever
returns.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from conductor.claims import Claim, Ledger
from conductor.intake import serve
from conductor.outcomes import Broke, Done, HandedOff, Refused, Skipped
from conductor.procedure import Procedure, Step
from conductor.seams import Assignment
from tests._fakes import (
    CollectingTasking,
    RecordingControl,
    RecordingRunning,
    repertoire_of,
)

if TYPE_CHECKING:
    from collections.abc import Callable


BEAMLINE = "2-bm"
ROUTINES = frozenset({"tomo_scan"})
"""What the engine in these checks can run, and so what the loop asks for."""
EXECUTION = "an-execution"


def _turns(count: int) -> Callable[[], bool]:
    """A `keep_going` that allows exactly this many passes."""
    remaining = iter(range(count))
    return lambda: next(remaining, None) is not None


def _assignment(
    execution_id: str = EXECUTION,
    *,
    name: str = "tomography",
    start: int = 0,
    stopped: bool = False,
) -> Assignment:
    return Assignment(
        execution_id=execution_id,
        procedure=Procedure(
            name=name,
            steps=(
                Step.setting(record="2bmb:m1", value=1.0),
                Step(routine="tomo_scan", claim=Claim.over("2bmb:cam1:")),
            ),
        ),
        step_ids=("step-one", "step-two"),
        start=start,
        stopped=stopped,
    )


def _serve(
    keeper: CollectingTasking,
    *,
    turns: int = 1,
    ledger: Ledger | None = None,
    slept: list[float] | None = None,
    said: list[str] | None = None,
    engine: RecordingRunning | None = None,
    runs: frozenset[str] = ROUTINES,
) -> tuple[RecordingControl, RecordingRunning]:
    control = RecordingControl()
    driven = engine if engine is not None else RecordingRunning()
    serve(
        keeper,
        BEAMLINE,
        running=repertoire_of(control, driven),
        runs=runs,
        wait=7.0,
        backoff=3.0,
        ledger=ledger,
        keep_going=_turns(turns),
        pause=(slept if slept is not None else []).append,
        note=(said if said is not None else []).append,
    )
    return control, driven


def test_the_loop_asks_for_work_naming_what_its_engine_runs() -> None:
    """Every ask, not the first one.

    A loop that sent the set once and dropped it afterwards would be
    filtered on its first poll and open to everything on the rest, which
    is the shape of failure that only appears after a conductor has been
    up a while.
    """
    keeper = CollectingTasking()

    _serve(keeper, turns=3, runs=frozenset({"tomo_scan", "flat_field"}))

    assert [runs for _, runs, _ in keeper.asked] == [frozenset({"tomo_scan", "flat_field"})] * 3


def test_a_loop_with_no_engine_asks_for_work_that_needs_none() -> None:
    """Which is a supported deployment and not a broken one: a conductor
    whose procedures only set records has no engine to name."""
    keeper = CollectingTasking()

    _serve(keeper, runs=frozenset())

    assert [runs for _, runs, _ in keeper.asked] == [frozenset()]


def test_an_idle_beamline_asks_again_and_claims_nothing() -> None:
    """The state a conductor spends almost all of its time in.

    Each ask is already a held request, so a turn that finds nothing has
    waited the whole time it was going to wait. Anything added on top
    would be latency charged to the next dispatch for no reason.
    """
    keeper = CollectingTasking()
    slept: list[float] = []

    _serve(keeper, turns=3, slept=slept)

    assert keeper.asked == [(BEAMLINE, ROUTINES, 7.0)] * 3
    assert keeper.claimed == []
    assert slept == []


def test_work_dispatched_here_is_claimed_and_then_walked() -> None:
    """The whole point, in one turn."""
    keeper = CollectingTasking(waiting=[_assignment()])

    control, engine = _serve(keeper)

    assert keeper.claimed == [EXECUTION]
    assert control.moves == [("2bmb:m1", 1.0)]
    assert [routine for routine, _, _ in engine.asked] == ["tomo_scan"]


def test_every_step_is_reported_against_the_execution_that_was_claimed() -> None:
    """A walk reports by index, so the binding is what says which record.

    Getting this wrong would file a beamline's whole day against one
    execution, and every report would be accepted.
    """
    keeper = CollectingTasking(waiting=[_assignment()])

    _serve(keeper)

    assert [(execution, index) for execution, index, _ in keeper.reported] == [
        (EXECUTION, 0),
        (EXECUTION, 1),
    ]
    assert all(isinstance(outcome, Done) for _, _, outcome in keeper.reported)
    assert keeper.finished == [EXECUTION]


def test_an_execution_another_conductor_claimed_first_is_not_walked() -> None:
    """Losing the race is ordinary, and the loser must touch no hardware.

    A conductor that walked anyway would be the second driver on devices
    the winner is holding, which is the collision this package exists to
    prevent, arranged by the package itself.
    """
    keeper = CollectingTasking(waiting=[_assignment()], grants_claims=False)

    control, engine = _serve(keeper)

    assert keeper.claimed == [EXECUTION]
    assert control.moves == []
    assert engine.asked == []
    assert keeper.reported == []


def test_a_conductor_that_lost_one_claim_goes_back_for_the_next() -> None:
    """A lost claim is not a failure, so it costs no backoff."""
    keeper = CollectingTasking(waiting=[_assignment()], grants_claims=False)
    slept: list[float] = []

    _serve(keeper, turns=2, slept=slept)

    assert len(keeper.asked) == 2
    assert slept == []


def test_an_keeper_that_cannot_be_reached_is_waited_out_and_asked_again() -> None:
    """The failure a beamline sees most: the keeper restarting, or a network blip.

    The loop has one policy for everything that goes wrong, so this is
    also the arm that catches a refusal nobody will ever grant. A daemon
    that exited instead would hand a service manager a crash loop, with
    the same messages spread over process lifetimes.
    """
    keeper = CollectingTasking(refuses_take=ConnectionError("keeper.example did not answer"))
    slept: list[float] = []
    said: list[str] = []

    _serve(keeper, turns=3, slept=slept, said=said)

    assert len(keeper.asked) == 3
    assert slept == [3.0, 3.0, 3.0]
    assert any("did not answer" in line for line in said)


def test_a_failure_says_which_exception_it_was() -> None:
    """The cost of catching broadly, paid down by what the line carries.

    A bug in an adapter reaches the same arm as an unreachable keeper, so
    the type and the message are the only things that tell them apart.
    """
    keeper = CollectingTasking(refuses_take=KeyError("step_id"))
    said: list[str] = []

    _serve(keeper, said=said)

    assert any("KeyError" in line for line in said)


def test_a_report_that_cannot_be_delivered_does_not_end_the_loop() -> None:
    """The walk stops, the execution stays open, and the conductor carries on.

    An execution left open is the accurate record of a driver that could
    not report rather than a gap in one, so nothing here reaches for a
    closing call over a connection that has just failed.
    """
    keeper = CollectingTasking(
        waiting=[_assignment(), _assignment("a-later-execution")],
        refuses_report=ConnectionError("the socket went away"),
    )

    _serve(keeper, turns=2)

    assert keeper.finished == []
    assert keeper.claimed == [EXECUTION, "a-later-execution"]


def test_a_broken_steps_message_is_said_in_the_log_and_only_its_class_reported() -> None:
    """The keeper takes the class name alone, so the log is where the message goes."""
    keeper = CollectingTasking(waiting=[_assignment()])
    said: list[str] = []

    _serve(keeper, said=said, engine=RecordingRunning(breaks_on="tomo_scan"))

    _, index, broke = keeper.reported[1]
    assert isinstance(broke, Broke)
    assert (index, broke.cause) == (1, "RuntimeError")
    assert f"{EXECUTION}: step 1 broke: RuntimeError: the engine refused tomo_scan" in said


def test_a_broken_steps_message_is_said_even_when_its_report_cannot_be_delivered() -> None:
    """Said before the report, so a report that fails does not take the only copy with it."""
    keeper = CollectingTasking(
        waiting=[
            Assignment(
                execution_id=EXECUTION,
                procedure=Procedure(
                    name="one_scan",
                    steps=(Step(routine="tomo_scan", claim=Claim.over("2bmb:cam1:")),),
                ),
                step_ids=("step-one",),
                start=0,
                stopped=False,
            )
        ],
        refuses_report=ConnectionError("the socket went away"),
    )
    said: list[str] = []

    _serve(keeper, said=said, engine=RecordingRunning(breaks_on="tomo_scan"))

    assert keeper.reported == []
    assert any("RuntimeError: the engine refused tomo_scan" in line for line in said)


def test_the_ledger_it_is_given_is_the_one_the_walk_holds_claims_in() -> None:
    """Two conductors in one process share a ledger or share nothing.

    A claim held outside this loop has to refuse a step inside it, and
    the only way that happens is if the ledger handed in is the one the
    walk consults.
    """
    book = Ledger()
    book.acquire("something-else", Claim.over("2bmb:m1"))
    keeper = CollectingTasking(waiting=[_assignment()])

    control, _ = _serve(keeper, ledger=book)

    assert control.moves == []
    assert isinstance(keeper.reported[0][2], Refused)


def test_a_loop_that_is_told_to_stop_before_its_first_turn_asks_nothing() -> None:
    """`keep_going` is checked before the ask, not after it.

    A conductor stopping would otherwise hold one more request open for
    the whole wait, which is how a shutdown takes half a minute.
    """
    keeper = CollectingTasking(waiting=[_assignment()])

    _serve(keeper, turns=0)

    assert keeper.asked == []
    assert keeper.claimed == []


def test_a_walk_in_progress_finishes_before_a_stop_takes_effect() -> None:
    """Checked between turns rather than inside one.

    A conductor that dropped a procedure half-walked would leave the
    hardware wherever the last step put it, with the record saying
    nothing about why the rest never ran.
    """
    keeper = CollectingTasking(waiting=[_assignment()])

    _serve(keeper, turns=1)

    assert len(keeper.reported) == 2
    assert keeper.finished == [EXECUTION]


def test_a_walk_that_hands_off_parks_its_execution_and_the_loop_asks_again() -> None:
    """Nothing here waits for the work: the next turn asks for more."""
    keeper = CollectingTasking(waiting=[_assignment()])
    said: list[str] = []

    _serve(keeper, turns=2, said=said, engine=RecordingRunning(hands_off="tomo_scan"))

    assert [type(outcome) for _, _, outcome in keeper.reported] == [Done, HandedOff]
    assert (keeper.parked, keeper.finished) == ([EXECUTION], [])
    assert len(keeper.asked) == 2
    assert any("parked" in line for line in said)


def test_a_walk_taken_back_starts_where_its_assignment_says() -> None:
    """The record knows how far an earlier walk got, and only the record does."""
    keeper = CollectingTasking(waiting=[_assignment(start=1)])
    said: list[str] = []

    control, engine = _serve(keeper, said=said)

    assert control.moves == []
    assert [routine for routine, _, _ in engine.asked] == ["tomo_scan"]
    assert [index for _, index, _ in keeper.reported] == [1]
    assert keeper.finished == [EXECUTION]
    assert any("continuing tomography from step 1" in line for line in said)


def test_a_walk_taken_back_from_work_that_did_not_complete_closes_the_execution() -> None:
    keeper = CollectingTasking(waiting=[_assignment(start=1, stopped=True)])

    control, engine = _serve(keeper)

    assert (control.moves, engine.asked) == ([], [])
    assert [(index, type(outcome)) for _, index, outcome in keeper.reported] == [(1, Skipped)]
    assert keeper.finished == [EXECUTION]
