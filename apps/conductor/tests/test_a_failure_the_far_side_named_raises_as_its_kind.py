"""A failure the far side named the kind of raises as that kind, whichever engine heard it.

The kind is what the next round of a plan acts on: a place that could not
take the work points at another place, input that is not usable points at
the step before, and access refused points at a person. It travels as the
error's class name, which a walk reports for every step that broke, so
each kind is a class of its own and a move and a process raise the same
one for the same kind.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from conductor.adapters.globus_move import FAILED, GlobusMove, Places, TransferRefusedError
from conductor.adapters.globus_process import ComputeRefusedError, GlobusProcess, places_from
from conductor.seams import FAILURE_KINDS, Ran, Said

if TYPE_CHECKING:
    from collections.abc import Callable


@dataclass
class _FarSide:
    """A service of either kind that takes any work and then says it failed."""

    said: Said

    def submit(self, **_: object) -> str:
        return "task-1"

    def state(self, reference: str) -> Said:
        return self.said


def _move(far: _FarSide) -> Callable[[], Ran]:
    engine = GlobusMove(
        transfers=far,
        routines=frozenset({"move"}),
        places=Places.parse("here=c1:/ there=c2:/", "here>there"),
        settle_timeout=1.0,
        poll_interval=0.0,
    )
    return lambda: engine.run("move", {"path": "scan.h5", "from": "here", "to": "there"}, None)


def _process(far: _FarSide) -> Callable[[], Ran]:
    engine = GlobusProcess(
        computes=far,
        routines=frozenset({"process"}),
        places=places_from("here=/srv/here"),
        configs={"recon": {"rotation-axis": 1024.0}},
        settle_timeout=1.0,
        poll_interval=0.0,
    )
    step = {"config": "recon", "at": "here", "input": "scan.h5", "output": "recon/"}
    return lambda: engine.run("process", step, None)


ENGINES = pytest.mark.parametrize(
    ("build", "unnamed"),
    [(_move, TransferRefusedError), (_process, ComputeRefusedError)],
    ids=["move", "process"],
)


@ENGINES
@pytest.mark.parametrize("kind", sorted(FAILURE_KINDS))
def test_a_failure_of_a_named_kind_raises_that_kinds_error_with_the_reason_and_reference(
    build: Callable[[_FarSide], Callable[[], Ran]], unnamed: type[Exception], kind: str
) -> None:
    run = build(_FarSide(Said(FAILED, "the reason the far side gave", kind)))

    with pytest.raises(FAILURE_KINDS[kind]) as raised:
        run()

    assert type(raised.value) is FAILURE_KINDS[kind]
    assert "the reason the far side gave" in str(raised.value)
    assert "task-1" in str(raised.value)


@ENGINES
@pytest.mark.parametrize("kind", ["", "weather"], ids=["no-kind", "unknown-kind"])
def test_a_failure_of_no_kind_or_an_unknown_one_raises_the_engines_own_refusal(
    build: Callable[[_FarSide], Callable[[], Ran]], unnamed: type[Exception], kind: str
) -> None:
    run = build(_FarSide(Said(FAILED, "the reason the far side gave", kind)))

    with pytest.raises(unnamed, match="the reason the far side gave"):
        run()


def test_every_kind_raises_an_error_of_its_own_so_the_record_can_tell_them_apart() -> None:
    names = {error.__name__ for error in FAILURE_KINDS.values()}

    assert len(names) == len(FAILURE_KINDS)
