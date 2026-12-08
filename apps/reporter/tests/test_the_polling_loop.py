"""The polling loop runs pass after pass until its flag is set, and says what it is doing.

Two of the lines it prints are read by the installer from the journal to
decide whether an install worked, so they are checked here against the names
the installer greps for as well as against what the loop actually prints.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from reporter.placing import Finished
from reporter.watcher import ACCOUNTING, PASS_FAILED, serve
from reporter.watching import Handover, UnknownWorkError

INSTALLER = Path(__file__).resolve().parents[1] / "infra" / "deploy" / "install.sh"


class _Record:
    """The record as the loop asks it, setting the stop flag on a chosen pass."""

    def __init__(
        self,
        stopping: list[bool],
        *,
        stop_after: int,
        fails: bool = False,
        held: tuple[Handover, ...] = (),
    ) -> None:
        self.stopping = stopping
        self.stop_after = stop_after
        self.fails = fails
        self.held = held
        self.passes = 0
        self.finished_asked = 0

    def handovers(self) -> list[Handover]:
        self.passes += 1
        if self.passes >= self.stop_after:
            self.stopping[0] = True
        if self.fails:
            raise RuntimeError("the keeper did not answer")
        return list(self.held)

    def finished(self) -> Finished:
        self.finished_asked += 1
        return Finished(moves=(), outputs=())


class _Nobody:
    def ending(self, reference: str) -> None:
        _ = reference

    def record(self, intent: Any) -> None:
        _ = intent


class _Custody:
    def under(self, prefix: str) -> list[Any]:
        _ = prefix
        return []


class _Stranger(_Nobody):
    """A far side that recognises no reference, as one service of several does."""

    def ending(self, reference: str) -> None:
        raise UnknownWorkError(reference)


def _serve(record: _Record, stopping: list[bool], placing: Any = None, watching: Any = None) -> int:
    return serve(
        record,
        watching or _Nobody(),
        _Nobody(),
        placing,
        pause=0,
        where="19-bm",
        asking=("tomoscan",),
        stopping=stopping,
    )


def test_the_loop_says_what_it_accounts_for_and_stops_on_its_flag(
    capsys: pytest.CaptureFixture[str],
) -> None:
    stopping = [False]
    record = _Record(stopping, stop_after=2)

    status = _serve(record, stopping)

    assert status == 0
    assert record.passes == 2
    assert capsys.readouterr().out.splitlines()[0] == f"{ACCOUNTING} at 19-bm, asking tomoscan"


def test_a_pass_that_fails_is_said_and_the_loop_goes_on(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A keeper that did not answer one pass is not a reason to stop accounting."""
    stopping = [False]
    record = _Record(stopping, stop_after=2, fails=True)

    _serve(record, stopping)

    assert record.passes == 2
    assert capsys.readouterr().err.count(f"{PASS_FAILED}: the keeper did not answer") == 2


def test_a_handover_nothing_recognises_is_said_once_however_many_passes_it_stays(
    capsys: pytest.CaptureFixture[str],
) -> None:
    stopping = [False]
    elsewhere = Handover(reference="a-globus-task", execution_id=uuid4(), step_id=uuid4())
    record = _Record(stopping, stop_after=3, held=(elsewhere,))

    _serve(record, stopping, watching=_Stranger())

    assert record.passes == 3
    assert capsys.readouterr().err.count("a-globus-task: nothing asked recognises this") == 1


def test_custody_is_asked_only_when_it_was_handed_in() -> None:
    stopping = [False]
    record = _Record(stopping, stop_after=1)
    _serve(record, stopping)
    assert record.finished_asked == 0

    stopping = [False]
    record = _Record(stopping, stop_after=1)
    _serve(record, stopping, placing=_Custody())
    assert record.finished_asked == 1


@pytest.mark.parametrize("phrase", [ACCOUNTING, PASS_FAILED], ids=["accounting", "pass failed"])
def test_the_installer_reads_the_journal_for_what_the_loop_prints(phrase: str) -> None:
    """The installer decides whether an install worked by these two phrases.

    Spelled in two languages, so nothing would notice one of them changing:
    the installer would wait out its whole timeout and refuse a working
    process, or pass a failing one.
    """
    greps = re.findall(r'grep -(?:q|c) "([^"]+)"', INSTALLER.read_text(encoding="utf-8"))
    assert phrase in greps
