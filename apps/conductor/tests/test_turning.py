"""What one pass over a pursuit does, against a record that is a double.

Every case here is about the decision rather than the wire, so the port is
a recording stub. The one thing worth saying about it is that it counts
calls: several of these assert that a pass did *not* ask something, which
is how the sequencing rules show up from outside.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from conductor.turning import (
    Closed,
    Idled,
    Opened,
    Pursuit,
    Rejected,
    Round,
    Settled,
    Spent,
    Waited,
    Watched,
    turn_once,
)


@dataclass
class _Record:
    """A pursuit record that answers from what it was handed."""

    ended_executions: frozenset[str] = frozenset()
    answers: frozenset[str] = frozenset()
    closes_as: Closed = field(default_factory=lambda: Closed(outcome="Advanced"))
    refuses_open: bool = False

    opened: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    closed: list[tuple[str, int]] = field(default_factory=list[tuple[str, int]])
    asked_ended_about: list[str] = field(default_factory=list[str])

    def pursuits(self) -> list[Pursuit]:
        return []

    def ended(self, execution_id: str) -> bool:
        self.asked_ended_about.append(execution_id)
        return execution_id in self.ended_executions

    def answered(self, inquiry_id: str) -> bool:
        return inquiry_id in self.answers

    def open_round(self, pursuit_id: str, execution_id: str) -> str | None:
        self.opened.append((pursuit_id, execution_id))
        if self.refuses_open:
            return None
        return f"inquiry-for-{execution_id}"

    def close_round(self, pursuit_id: str, index: int) -> Closed:
        self.closed.append((pursuit_id, index))
        return self.closes_as


def _pursuit(*rounds: Round) -> Pursuit:
    return Pursuit(pursuit_id="p1", rounds=rounds)


def _spent(dimension: str, *rounds: Round) -> Pursuit:
    return Pursuit(pursuit_id="p1", rounds=rounds, exhausted_by=dimension)


def _advanced(index: int, observed: str, dispatched: str) -> Round:
    return Round(
        index=index,
        execution_id=observed,
        inquiry_id=f"i{index}",
        outcome="Advanced",
        dispatched_id=dispatched,
    )


def test_a_pursuit_with_no_rounds_asks_about_nothing_whatever_has_ended() -> None:
    """The first observation is the starter's to name. An execution that
    ended at the beamline before or after the pursuit began is somebody
    else's work, and asking about it would be choosing what the
    authorization acts on first."""
    record = _Record(ended_executions=frozenset({"older", "newer"}))

    turn = turn_once(record, _pursuit())

    assert turn == Idled(pursuit_id="p1")
    assert record.opened == []
    assert record.asked_ended_about == []


def test_an_advanced_round_whose_dispatch_has_ended_opens_a_round_on_that_dispatch() -> None:
    record = _Record(ended_executions=frozenset({"d1"}))

    turn = turn_once(record, _pursuit(_advanced(0, observed="seed", dispatched="d1")))

    assert turn == Opened(pursuit_id="p1", execution_id="d1", inquiry_id="inquiry-for-d1")
    assert record.opened == [("p1", "d1")]


def test_an_advanced_round_whose_dispatch_has_not_ended_is_watched_and_opens_nothing() -> None:
    record = _Record()

    turn = turn_once(record, _pursuit(_advanced(0, observed="seed", dispatched="d1")))

    assert turn == Watched(pursuit_id="p1", execution_id="d1")
    assert record.opened == []


def test_whether_work_has_ended_is_asked_only_of_the_execution_the_pursuit_dispatched() -> None:
    record = _Record(ended_executions=frozenset({"d1"}))

    turn_once(record, _pursuit(_advanced(0, observed="seed", dispatched="d1")))

    assert record.asked_ended_about == ["d1"]


def test_an_ended_execution_the_pursuit_did_not_dispatch_is_never_asked_about() -> None:
    """A person's scan, another pursuit's work, or anything from before the
    pursuit began. Asking about one would start a second line of work
    inside this pursuit that never rejoins the first."""
    record = _Record(ended_executions=frozenset({"someone-elses", "from-last-month"}))

    turn = turn_once(record, _pursuit(_advanced(0, observed="seed", dispatched="d1")))

    assert turn == Watched(pursuit_id="p1", execution_id="d1")
    assert record.opened == []


def test_the_dispatch_asked_about_is_the_latest_rounds_and_not_an_earlier_ones() -> None:
    record = _Record(ended_executions=frozenset({"d1", "d2"}))
    rounds = (
        _advanced(0, observed="seed", dispatched="d1"),
        _advanced(1, observed="d1", dispatched="d2"),
    )

    turn = turn_once(record, _pursuit(*rounds))

    assert isinstance(turn, Opened)
    assert turn.execution_id == "d2"


def test_the_latest_round_is_found_by_its_index_and_not_its_place_in_the_list() -> None:
    record = _Record(ended_executions=frozenset({"d1", "d2"}))
    rounds = (
        _advanced(1, observed="d1", dispatched="d2"),
        _advanced(0, observed="seed", dispatched="d1"),
    )

    turn = turn_once(record, _pursuit(*rounds))

    assert isinstance(turn, Opened)
    assert turn.execution_id == "d2"


def test_a_resumed_pursuit_whose_latest_round_did_not_advance_asks_about_nothing() -> None:
    record = _Record(ended_executions=frozenset({"d1", "since-the-hold"}))
    rounds = (
        _advanced(0, observed="seed", dispatched="d1"),
        Round(index=1, execution_id="d1", inquiry_id="i1", outcome="Stalled"),
    )

    turn = turn_once(record, _pursuit(*rounds))

    assert turn == Idled(pursuit_id="p1")
    assert record.opened == []


def test_an_open_the_record_refuses_is_reported_and_nothing_else_is_tried() -> None:
    record = _Record(ended_executions=frozenset({"d1", "someone-elses"}), refuses_open=True)

    turn = turn_once(record, _pursuit(_advanced(0, observed="seed", dispatched="d1")))

    assert turn == Rejected(pursuit_id="p1", execution_id="d1")
    assert record.opened == [("p1", "d1")]


def test_an_open_round_whose_inquiry_is_unanswered_waits_and_opens_nothing() -> None:
    record = _Record(ended_executions=frozenset({"d1"}))
    waiting = Round(index=0, execution_id="seed", inquiry_id="i0")

    turn = turn_once(record, _pursuit(waiting))

    assert turn == Waited(pursuit_id="p1", inquiry_id="i0")
    assert record.opened == []
    assert record.closed == []


def test_an_open_round_whose_inquiry_is_answered_is_closed_rather_than_added_to() -> None:
    record = _Record(
        ended_executions=frozenset({"d1"}),
        answers=frozenset({"i0"}),
        closes_as=Closed(outcome="Advanced", dispatched_id="x9"),
    )
    waiting = Round(index=0, execution_id="seed", inquiry_id="i0")

    turn = turn_once(record, _pursuit(waiting))

    assert turn == Settled(pursuit_id="p1", index=0, outcome="Advanced", dispatched_id="x9")
    assert record.closed == [("p1", 0)]
    assert record.opened == []


def test_the_round_closed_is_the_open_one_and_not_the_last_one() -> None:
    """An index taken from the end of the list would close the wrong round
    where an earlier one is still open, which is the shape a driver that
    counted rounds instead of reading them would produce."""
    record = _Record(answers=frozenset({"i1"}))
    rounds = (
        Round(index=0, execution_id="a", inquiry_id="i0", outcome="Advanced"),
        Round(index=1, execution_id="b", inquiry_id="i1"),
    )

    turn_once(record, _pursuit(*rounds))

    assert record.closed == [("p1", 1)]


def test_a_close_that_stops_the_pursuit_is_reported_with_its_outcome() -> None:
    record = _Record(answers=frozenset({"i0"}), closes_as=Closed(outcome="Completed"))
    waiting = Round(index=0, execution_id="seed", inquiry_id="i0")

    turn = turn_once(record, _pursuit(waiting))

    assert turn == Settled(pursuit_id="p1", index=0, outcome="Completed", dispatched_id=None)


def test_a_spent_pursuit_asks_nothing_and_names_the_dimension_that_ran_out() -> None:
    """Its dispatch has ended, so a pursuit with room would open a round
    here. The record would refuse it on every pass with the conflict a
    lost race gets, and the two would read alike in a log."""
    record = _Record(ended_executions=frozenset({"d1"}))

    turn = turn_once(record, _spent("Tokens", _advanced(0, observed="seed", dispatched="d1")))

    assert turn == Spent(pursuit_id="p1", dimension="Tokens")
    assert record.opened == []
    assert record.asked_ended_about == []


def test_a_spent_pursuit_still_closes_a_round_whose_answer_landed() -> None:
    record = _Record(answers=frozenset({"i0"}), closes_as=Closed(outcome="Stalled"))
    waiting = Round(index=0, execution_id="seed", inquiry_id="i0")

    turn = turn_once(record, _spent("WallSeconds", waiting))

    assert turn == Settled(pursuit_id="p1", index=0, outcome="Stalled", dispatched_id=None)
    assert record.closed == [("p1", 0)]


def test_a_spent_pursuit_with_a_question_outstanding_waits_on_it() -> None:
    record = _Record()
    waiting = Round(index=0, execution_id="seed", inquiry_id="i0")

    turn = turn_once(record, _spent("Rounds", waiting))

    assert turn == Waited(pursuit_id="p1", inquiry_id="i0")
