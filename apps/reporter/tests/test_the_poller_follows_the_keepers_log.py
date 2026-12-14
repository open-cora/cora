"""The poller follows the keeper's log for what it is owed an account of.

`HttpTracking` against a keeper that is a double serving a scripted log a page
at a time. What it has to get right is the part of the log that is easy to
misread: an ending matched to its handoff whichever arrives first, a handoff at
a second parking after the first was claimed back, executions at another
beamline left alone, a log longer than a page, and a pass that reads only what
was committed since the last.

Every event is built from exactly the keys the adapter declares it reads, so a
fold that started reading a key it had not declared fails here, and the
development tree compares the declared keys against the keeper's own.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest

from reporter.adapters.http_keeper import (
    CLAIMED,
    CUSTODY,
    DISPATCHED,
    DISPATCHED_STEP_KEYS,
    DONE,
    ENDED,
    EXECUTION,
    FOLDED,
    HANDED_OFF,
    LOG_PAGE,
    LOG_PAGE_KEYS,
    LOGGED_EVENT_KEYS,
    PARKED,
    PLACING_WINDOW,
    HttpTracking,
)
from reporter.seams import RefusedError
from reporter.watching import Handover
from tests._fakes import Answer, Sent

if TYPE_CHECKING:
    from collections.abc import Mapping

BASE = "http://keeper.test"
MOVE_OPERATION, PROCESS_OPERATION, SCAN_OPERATION = uuid4(), uuid4(), uuid4()
COLLECT_OPERATION = uuid4()
COMPLETED, ABORTED, FAILED = (
    "ExecutionStepEngineCompleted",
    "ExecutionStepEngineAborted",
    "ExecutionStepEngineFailed",
)


@dataclass
class _Keeper:
    """Serves its log from a cursor a page at a time, and other reads by path, recording each."""

    log: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    reads: dict[str, Any] = field(default_factory=dict[str, Any])
    refusing: int | None = None
    sent: list[Sent] = field(default_factory=list[Sent])

    def get(
        self,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Answer:
        self.sent.append(Sent("GET", url, params=params, headers=headers))
        path = url.removeprefix(BASE)
        if path != "/events":
            return Answer(200, self.reads[path])
        if self.refusing is not None:
            return Answer(self.refusing, None, text="not granted")
        asked = params or {}
        start = int(asked.get("after", "0"))
        items = self.log[start : start + int(asked["limit"])]
        page = {"items": items, "next_cursor": str(start + len(items)) if items else None}
        assert set(page) == set(LOG_PAGE_KEYS)
        return Answer(200, page)

    def log_reads(self) -> list[Mapping[str, str]]:
        return [sent.params or {} for sent in self.sent if sent.url == f"{BASE}/events"]

    def reads_of(self, path: str) -> int:
        return sum(1 for sent in self.sent if sent.url == BASE + path)

    def append(self, stream_type: str, event_type: str, stream_id: UUID, payload: Any) -> None:
        event = {
            "position": len(self.log) + 1,
            "stream_type": stream_type,
            "stream_id": str(stream_id),
            "event_type": event_type,
            "payload": payload,
        }
        assert set(event) == set(LOGGED_EVENT_KEYS)
        self.log.append(event)

    def say(self, kind: str, execution: UUID, **payload: Any) -> None:
        """One Execution event, built from exactly the payload keys the fold declares it reads."""
        assert set(payload) == set(FOLDED[kind]), (
            f"{kind} reads {FOLDED[kind]}, built with {payload}"
        )
        self.append(EXECUTION, kind, execution, payload)

    def dispatch(self, *runs: UUID, beamline: str = "19-bm", procedure: UUID | None = None) -> _Run:
        """An execution of a procedure whose steps are the given procedure steps, in order."""
        execution, procedure_id = uuid4(), procedure or uuid4()
        steps = [uuid4() for _ in runs]
        dispatched = [
            {"id": str(step), "procedure_step_id": str(run)}
            for step, run in zip(steps, runs, strict=True)
        ]
        assert all(set(step) == set(DISPATCHED_STEP_KEYS) for step in dispatched)
        self.say(
            DISPATCHED,
            execution,
            procedure_id=str(procedure_id),
            beamline=beamline,
            steps=dispatched,
        )
        return _Run(self, execution, procedure_id, steps)


@dataclass
class _Run:
    """One dispatched execution, and the events a walk and a far side write about it."""

    keeper: _Keeper
    execution: UUID
    procedure: UUID
    steps: list[UUID]

    def done(self, index: int) -> _Run:
        self.keeper.say(DONE, self.execution, index=index)
        return self

    def handed_off(self, index: int, reference: str) -> _Run:
        self.keeper.say(HANDED_OFF, self.execution, index=index, engine_reference=reference)
        return self

    def ended_by_engine(self, index: int, how: str = COMPLETED) -> _Run:
        self.keeper.say(how, self.execution, step_id=str(self.steps[index]))
        return self

    def parked(self) -> _Run:
        self.keeper.say(PARKED, self.execution)
        return self

    def claimed(self) -> _Run:
        self.keeper.say(CLAIMED, self.execution)
        return self

    def ended(self) -> _Run:
        self.keeper.say(ENDED, self.execution)
        return self


def _tracking(keeper: _Keeper, **settings: Any) -> HttpTracking:
    return HttpTracking(keeper, BASE, "token", **settings)


def _procedure(keeper: _Keeper, **runs: tuple[UUID, dict[str, str]]) -> dict[str, UUID]:
    """A procedure of run steps, each running an operation with parameters, and its step ids."""
    steps = {name: uuid4() for name in runs}
    procedure = uuid4()
    keeper.reads[f"/procedures/{procedure}"] = {
        "steps": [
            {
                "kind": "run",
                "step_id": str(steps[name]),
                "operation_id": str(operation),
                "parameters": parameters,
            }
            for name, (operation, parameters) in runs.items()
        ]
    }
    keeper.reads[f"/operations/{MOVE_OPERATION}"] = {"name": "move"}
    keeper.reads[f"/operations/{PROCESS_OPERATION}"] = {"name": "process"}
    keeper.reads[f"/operations/{SCAN_OPERATION}"] = {"name": "tomography_scan"}
    keeper.reads[f"/operations/{COLLECT_OPERATION}"] = {"name": "collect"}
    return {"procedure": procedure, **steps}


A_MOVE = (MOVE_OPERATION, {"path": "results/a.h5/", "from": "alcf", "to": "19-bm"})
A_PROCESS = (PROCESS_OPERATION, {"config": "c", "at": "alcf", "output": "analysis/a_rec/"})
A_SCAN = (SCAN_OPERATION, {"path": "x"})
A_COLLECT = (COLLECT_OPERATION, {"config": "fly-360", "at": "19-bm", "output": "runs/p7/"})


def test_a_handed_off_step_is_owed_an_account_until_its_run_is_given_an_ending() -> None:
    keeper = _Keeper()
    run = keeper.dispatch(uuid4()).handed_off(0, "transfer-7").parked()
    tracking = _tracking(keeper)

    assert tracking.handovers() == [Handover("transfer-7", run.execution, run.steps[0])]

    run.ended_by_engine(0)
    assert tracking.handovers() == []


@pytest.mark.parametrize("how", [ABORTED, FAILED])
def test_a_run_that_ended_badly_is_accounted_for_as_surely_as_one_that_completed(how: str) -> None:
    keeper = _Keeper()
    keeper.dispatch(uuid4()).handed_off(0, "transfer-7").parked().ended_by_engine(0, how)

    assert _tracking(keeper).handovers() == []


def test_an_ending_logged_before_its_handoff_still_accounts_for_it() -> None:
    """A scan can end in the moment between the walk handing it off and parking."""
    keeper = _Keeper()
    keeper.dispatch(uuid4()).ended_by_engine(0).handed_off(0, "scan-a").parked()

    assert _tracking(keeper).handovers() == []


def test_an_ending_for_another_step_leaves_the_handoff_owed() -> None:
    keeper = _Keeper()
    run = keeper.dispatch(uuid4(), uuid4()).ended_by_engine(0).handed_off(1, "transfer-7").parked()

    assert _tracking(keeper).handovers() == [Handover("transfer-7", run.execution, run.steps[1])]


def test_a_handoff_at_a_second_parking_is_owed_and_the_first_accounted_one_is_not() -> None:
    keeper = _Keeper()
    run = (
        keeper.dispatch(uuid4(), uuid4(), uuid4())
        .done(0)
        .handed_off(1, "scan-a")
        .parked()
        .ended_by_engine(1)
        .claimed()
        .handed_off(2, "transfer-b")
        .parked()
    )

    assert _tracking(keeper).handovers() == [Handover("transfer-b", run.execution, run.steps[2])]


def test_an_execution_at_another_beamline_is_left_alone_when_one_is_named() -> None:
    keeper = _Keeper()
    elsewhere = keeper.dispatch(uuid4(), beamline="2-bm").handed_off(0, "transfer-7").parked()

    assert _tracking(keeper, beamline="19-bm").handovers() == []
    assert _tracking(keeper).handovers() == [
        Handover("transfer-7", elsewhere.execution, elsewhere.steps[0])
    ]


def test_events_of_other_streams_and_execution_events_not_folded_change_nothing() -> None:
    keeper = _Keeper()
    run = keeper.dispatch(uuid4())
    keeper.append("Dataset", "DatasetManifestRegistered", uuid4(), {"beamline": "19-bm"})
    keeper.append(EXECUTION, "ExecutionStepEngineStarted", run.execution, {"step_id": "x"})
    keeper.append(EXECUTION, "ExecutionSetupsPinned", run.execution, {"pins": []})
    run.handed_off(0, "transfer-7").parked()

    assert _tracking(keeper).handovers() == [Handover("transfer-7", run.execution, run.steps[0])]


def test_every_place_address_custody_registered_is_once_held_after_it_is_withdrawn() -> None:
    keeper = _Keeper()
    dataset = uuid4()
    for kind, value in (
        ("DatasetRegistered", "19-bm:cora_test/handoff.bin"),
        ("DatasetAddressRegistered", "alcf:cora_test/handoff.bin"),
        ("DatasetAddressRegistered", "/gdata/elsewhere/handoff.bin"),
    ):
        scheme = "place" if ":" in value else "path"
        keeper.append(
            CUSTODY, kind, dataset, {"external_ref_scheme": scheme, "external_ref_value": value}
        )
    for value in ("19-bm:cora_test/handoff.bin", "alcf:cora_test/handoff.bin"):
        keeper.append(
            CUSTODY,
            "DatasetAddressWithdrawn",
            dataset,
            {"external_ref_scheme": "place", "external_ref_value": value},
        )

    assert _tracking(keeper).finished().once_held == {
        "19-bm:cora_test/handoff.bin",
        "alcf:cora_test/handoff.bin",
    }


def test_a_log_longer_than_a_page_is_read_to_its_end_and_the_next_pass_resumes_after_it() -> None:
    keeper = _Keeper()
    for _ in range(3):
        keeper.dispatch(uuid4()).done(0)
    tracking = _tracking(keeper, page=4)

    assert tracking.catch_up() == 6
    keeper.dispatch(uuid4()).handed_off(0, "transfer-7")
    assert tracking.catch_up() == 2

    assert [read.get("after") for read in keeper.log_reads()] == [None, "4", "6"]
    assert len(tracking.handovers()) == 1


def test_a_page_that_ends_exactly_at_the_end_of_the_log_keeps_the_cursor_it_had() -> None:
    keeper = _Keeper()
    keeper.dispatch(uuid4()).done(0)
    tracking = _tracking(keeper, page=2)

    tracking.catch_up()
    tracking.catch_up()

    assert [read.get("after") for read in keeper.log_reads()] == [None, "2", "2"]


def test_every_read_of_the_log_asks_for_a_full_page_with_the_principals_token() -> None:
    keeper = _Keeper()

    _tracking(keeper).catch_up()

    (read,) = [sent for sent in keeper.sent if sent.url == f"{BASE}/events"]
    assert read.params == {"limit": str(LOG_PAGE)}
    assert (read.headers or {}).get("Authorization") == "Bearer token"


def test_a_keeper_refusing_this_principal_its_log_is_raised_as_a_refusal() -> None:
    with pytest.raises(RefusedError):
        _tracking(_Keeper(refusing=403)).catch_up()


def test_a_move_done_and_a_move_completed_after_its_handoff_are_both_found() -> None:
    keeper = _Keeper()
    steps = _procedure(keeper, first=A_MOVE, second=A_MOVE)
    run = keeper.dispatch(steps["first"], steps["second"], procedure=steps["procedure"])
    run.done(0).handed_off(1, "transfer-7").parked().ended_by_engine(1).claimed().ended()

    moves = _tracking(keeper).finished().moves

    assert [move.step_id for move in moves] == run.steps
    assert (moves[0].path, moves[0].origin, moves[0].destination) == (
        "results/a.h5/",
        "alcf",
        "19-bm",
    )


@pytest.mark.parametrize("how", [None, ABORTED, FAILED])
def test_a_move_handed_off_and_running_aborted_or_failed_is_not_found(how: str | None) -> None:
    keeper = _Keeper()
    steps = _procedure(keeper, move=A_MOVE)
    run = keeper.dispatch(steps["move"], procedure=steps["procedure"]).handed_off(0, "t")
    if how is not None:
        run.ended_by_engine(0, how)
    run.ended()

    assert _tracking(keeper).finished().moves == ()


def test_a_finished_process_is_found_with_the_place_and_folder_it_wrote() -> None:
    keeper = _Keeper()
    steps = _procedure(keeper, process=A_PROCESS, scan=A_SCAN)
    run = keeper.dispatch(steps["process"], steps["scan"], procedure=steps["procedure"])
    run.done(0).done(1).ended()

    finished = _tracking(keeper).finished()

    assert finished.moves == ()
    assert [(o.step_id, o.place, o.path) for o in finished.outputs] == [
        (run.steps[0], "alcf", "analysis/a_rec/")
    ]


def test_a_finished_collect_is_found_with_its_place_and_folder_and_not_as_a_process() -> None:
    keeper = _Keeper()
    steps = _procedure(keeper, collect=A_COLLECT, process=A_PROCESS)
    run = keeper.dispatch(steps["collect"], steps["process"], procedure=steps["procedure"])
    run.done(0).done(1).ended()

    finished = _tracking(keeper).finished()

    assert [(c.step_id, c.place, c.path) for c in finished.collects] == [
        (run.steps[0], "19-bm", "runs/p7/")
    ]
    assert [o.step_id for o in finished.outputs] == [run.steps[1]]


def test_finished_work_is_found_while_parked_not_while_driven_and_again_once_ended() -> None:
    keeper = _Keeper()
    steps = _procedure(keeper, move=A_MOVE, scan=A_SCAN)
    run = keeper.dispatch(steps["move"], steps["scan"], procedure=steps["procedure"])
    tracking = _tracking(keeper)

    run.done(0).handed_off(1, "scan-a").parked()
    assert len(tracking.finished().moves) == 1
    run.ended_by_engine(1).claimed()
    assert tracking.finished().moves == ()
    run.ended()
    assert len(tracking.finished().moves) == 1


def test_only_the_newest_ended_executions_within_the_window_are_offered_to_custody() -> None:
    keeper = _Keeper()
    steps = _procedure(keeper, move=A_MOVE)
    runs = [
        keeper.dispatch(steps["move"], procedure=steps["procedure"]).done(0).ended()
        for _ in range(PLACING_WINDOW + 1)
    ]

    moves = _tracking(keeper).finished().moves

    assert len(moves) == PLACING_WINDOW
    assert runs[0].steps[0] not in {move.step_id for move in moves}


def test_a_procedure_and_an_operation_are_read_once_however_many_passes_ask() -> None:
    keeper = _Keeper()
    steps = _procedure(keeper, move=A_MOVE)
    keeper.dispatch(steps["move"], procedure=steps["procedure"]).done(0).ended()
    tracking = _tracking(keeper)

    tracking.finished()
    tracking.finished()

    assert keeper.reads_of(f"/procedures/{steps['procedure']}") == 1
    assert keeper.reads_of(f"/operations/{MOVE_OPERATION}") == 1
