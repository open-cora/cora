"""The pass over every pursuit, and what it does when one of them refuses.

`turn_once` is covered next door against the same kind of double. What is
here is only what the entrypoint adds: that every pursuit is attempted,
and that one refusing does not cost the others their turn.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from conductor.config import ConfigError, turner_from_mapping
from conductor.turner import turn_every
from conductor.turning import Closed, Pursuit, Round


@dataclass
class _Record:
    """A record that answers for several pursuits and can refuse some.

    `refuses` raises, which is a refusal the adapter does not recognise.
    `declines` answers an open with nothing, which is the record's
    conflict: another driver asked first, or the pursuit can no longer
    open a round.
    """

    running: tuple[Pursuit, ...] = ()
    refuses: frozenset[str] = frozenset()
    declines: frozenset[str] = frozenset()
    answers: frozenset[str] = frozenset()
    ended_executions: frozenset[str] = frozenset()
    opened: list[str] = field(default_factory=list[str])
    closed: list[str] = field(default_factory=list[str])

    def pursuits(self) -> tuple[Pursuit, ...]:
        return self.running

    def ended(self, execution_id: str) -> bool:
        return execution_id in self.ended_executions

    def answered(self, inquiry_id: str) -> bool:
        return inquiry_id in self.answers

    def open_round(self, pursuit_id: str, execution_id: str) -> str | None:
        if pursuit_id in self.refuses:
            raise RuntimeError(f"{pursuit_id} is out of budget")
        if pursuit_id in self.declines:
            return None
        self.opened.append(pursuit_id)
        return f"inquiry-{execution_id}"

    def close_round(self, pursuit_id: str, index: int) -> Closed:
        if pursuit_id in self.refuses:
            raise RuntimeError(f"{pursuit_id} would not close")
        self.closed.append(pursuit_id)
        return Closed(outcome="Advanced", dispatched_id="x1")


def _dispatched(pursuit_id: str, execution_id: str) -> Pursuit:
    """A pursuit whose one round advanced and dispatched this execution."""
    advanced = Round(
        index=0,
        execution_id="seed",
        inquiry_id="i0",
        outcome="Advanced",
        dispatched_id=execution_id,
    )
    return Pursuit(pursuit_id=pursuit_id, rounds=(advanced,))


def test_every_running_pursuit_gets_a_turn() -> None:
    record = _Record(
        running=(_dispatched("a", "e1"), _dispatched("b", "e2")),
        ended_executions=frozenset({"e1", "e2"}),
    )

    assert turn_every(record) == 2
    assert record.opened == ["a", "b"]


def test_a_pursuit_that_refuses_does_not_cost_the_others_their_turn() -> None:
    """The one thing this pass adds over turning a single pursuit. A budget
    can run out between the listing and the open, and that is a fact about
    one pursuit rather than a fault in the loop."""
    record = _Record(
        running=(_dispatched("broke", "e1"), _dispatched("fine", "e2")),
        refuses=frozenset({"broke"}),
        ended_executions=frozenset({"e1", "e2"}),
    )

    assert turn_every(record) == 1
    assert record.opened == ["fine"]


def test_a_pass_over_pursuits_with_nothing_to_do_moves_none() -> None:
    record = _Record(running=(Pursuit(pursuit_id="a"),))

    assert turn_every(record) == 0


def test_a_pursuit_waiting_on_a_thinker_is_not_counted_as_moved() -> None:
    waiting = Round(index=0, execution_id="e1", inquiry_id="i0")
    record = _Record(running=(Pursuit(pursuit_id="a", rounds=(waiting,)),))

    assert turn_every(record) == 0
    assert record.closed == []


def test_a_pursuit_whose_answer_landed_is_closed_and_counted() -> None:
    waiting = Round(index=0, execution_id="e1", inquiry_id="i0")
    record = _Record(
        running=(Pursuit(pursuit_id="a", rounds=(waiting,)),),
        answers=frozenset({"i0"}),
    )

    assert turn_every(record) == 1
    assert record.closed == ["a"]


def test_a_pursuit_waiting_on_its_dispatch_is_reported_and_not_counted_as_moved(
    capsys: pytest.CaptureFixture[str],
) -> None:
    record = _Record(running=(_dispatched("a", "e1"),))

    assert turn_every(record) == 0
    assert "pursuit a is waiting on execution e1" in capsys.readouterr().out


def test_a_pursuit_nobody_opened_a_round_for_is_reported_as_waiting_on_a_person(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The one state nothing here will move. Said on every pass, because the
    log is the only place a pursuit started without its first round shows
    up as doing nothing."""
    record = _Record(running=(Pursuit(pursuit_id="a"),))

    turn_every(record)

    assert "pursuit a has nothing to ask about until somebody opens a round" in (
        capsys.readouterr().out
    )


def test_an_open_the_record_declines_is_reported_and_not_counted_as_moved(
    capsys: pytest.CaptureFixture[str],
) -> None:
    record = _Record(
        running=(_dispatched("a", "e1"),),
        declines=frozenset({"a"}),
        ended_executions=frozenset({"e1"}),
    )

    assert turn_every(record) == 0
    assert "pursuit a was refused a round about e1" in capsys.readouterr().out


def test_a_spent_pursuit_is_reported_on_every_pass_and_never_counted_as_moved(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Said every pass for the reason a pursuit nobody opened a round for
    is: the record lists it as running, and nothing will move it."""
    spent = Pursuit(
        pursuit_id="a",
        rounds=_dispatched("a", "e1").rounds,
        exhausted_by="WallSeconds",
    )
    record = _Record(running=(spent,), ended_executions=frozenset({"e1"}))

    moved = [turn_every(record), turn_every(record)]

    said = capsys.readouterr().out
    assert moved == [0, 0]
    assert record.opened == []
    assert said.count("pursuit a has no WallSeconds left") == 2


def test_a_turner_configuration_needs_no_beamline_and_no_scopes() -> None:
    """A conductor's file is refused without a beamline. This one is not,
    because a turner watches every pursuit the record will show it."""
    config = turner_from_mapping({"keeper": {"base_url": "https://keeper:8443", "token": "t"}})

    assert config.base_url == "https://keeper:8443"
    assert config.pause > 0


def test_a_pause_of_zero_is_refused_rather_than_spinning() -> None:
    with pytest.raises(ConfigError, match="above zero"):
        turner_from_mapping(
            {"keeper": {"base_url": "https://keeper:8443", "token": "t"}, "turn": {"pause": 0}}
        )
