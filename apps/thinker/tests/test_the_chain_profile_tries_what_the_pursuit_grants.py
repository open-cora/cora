"""The chain profile inside a pursuit: what it tries from the pursuit's grants, and when it stops.

A clean execution a pursuit asked about is processed at the first compute
place the pursuit grants that it may also move data to, or at the
beamline's own place, and is referred when no granted place will do.

After a failure, the rules being held, all from the chain's own docstring: a place that
was unavailable is replaced by another the pursuit grants, the scan is
processed where it already is when that place is the beamline's, input
that could not be used is scanned again, refused access goes to a person,
and the third failure of one kind refers with the history.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from tests._fakes import RecordingKeeper
from thinker.__main__ import concluding_for
from thinker.case import Case, Outcome, Step
from thinker.conclusions import Abstain, Propose, Refer, Run
from thinker.config import ThinkerConfig
from thinker.pursuit import Pursuit, Round

if TYPE_CHECKING:
    from collections.abc import Mapping

    from thinker.seams import Concluding

THINKING = Path(__file__).resolve().parents[1] / "infra" / "thinking"

EXECUTION = "01a0f82d-21ef-7050-b28f-5251a1e83f5b"
SCANNED = "data/runs/earlier/"
FRESH_SCAN = f"data/runs/{EXECUTION}/"
FRESH_REC = f"analysis/runs/{EXECUTION}_rec/"

OPERATIONS: dict[str, list[dict[str, object]]] = {
    "collect": [{"operation_id": "op-collect", "name": "collect", "status": "Active"}],
    "move": [{"operation_id": "op-move", "name": "move", "status": "Active"}],
    "process": [{"operation_id": "op-process", "name": "process", "status": "Active"}],
}

DONE = Outcome("Done", None, None)

RESULT = "analysis/runs/x_rec/"


def _broke(cause: str) -> Outcome:
    return Outcome("Broken", None, cause)


def _loaded(beamline: str = "19-bm") -> Concluding:
    record = RecordingKeeper(
        walked={"execution_id": EXECUTION, "beamline": beamline, "steps": []},
        named=OPERATIONS,
    )
    sys.path.insert(0, str(THINKING))
    try:
        return concluding_for(
            ThinkerConfig(
                base_url="https://keeper.example", token="t", inference_profile="chain:inference"
            ),
            gathering=record,
        )
    finally:
        sys.path.remove(str(THINKING))


def _run(index: int, operation_id: str, parameters: Mapping[str, Any], became: Outcome) -> Step:
    return Step(
        index=index,
        step_id=f"step-{index}",
        asked={"kind": "run", "operation_id": operation_id, "parameters": dict(parameters)},
        became=became,
    )


def _collect(became: Outcome = DONE) -> Step:
    return _run(0, "op-collect", {"config": "smoke-19bm", "at": "19-bm", "output": SCANNED}, became)


def _move(to: str, became: Outcome = DONE) -> Step:
    return _run(1, "op-move", {"path": SCANNED, "from": "19-bm", "to": to}, became)


def _process(at: str, became: Outcome) -> Step:
    parameters = {"config": "tomocupy-19bm", "at": at, "input": SCANNED, "output": RESULT}
    return _run(2, "op-process", parameters, became)


def _plan_that(
    *, moved_to: str = "alcf", processed: Outcome = DONE, moved: Outcome = DONE
) -> tuple[Step, ...]:
    return (_collect(), _move(moved_to, moved), _process(moved_to, processed))


def _case(steps: tuple[Step, ...], *, execution_id: str = EXECUTION) -> Case:
    return Case(
        execution_id=execution_id, procedure="a plan", steps=steps, ended=True, objective="x"
    )


def _pursuit(
    *earlier: Case,
    compute: tuple[str, ...] = ("alcf", "19-bm"),
    places: tuple[str, ...] = ("19-bm", "alcf"),
    beamline: str = "19-bm",
) -> Pursuit:
    rounds = tuple(
        Round(
            index=index,
            execution_id=seen.execution_id,
            inquiry_id=f"inq-{index}",
            outcome="Advanced",
            dispatched_id="next",
            observed=seen,
        )
        for index, seen in enumerate(earlier)
    )
    current = Round(len(rounds), EXECUTION, "inq-now", None, None)
    return Pursuit(
        pursuit_id="pur-1",
        goal="reconstruct",
        beamline=beamline,
        status="Running",
        scopes=(),
        places=places,
        compute_places=compute,
        budget={"Rounds": 8},
        spent={"Rounds": len(rounds) + 1},
        rounds=(*rounds, current),
    )


def _pursued(steps: tuple[Step, ...], pursuit: Pursuit) -> Case:
    return Case(
        execution_id=EXECUTION,
        procedure="a plan",
        steps=steps,
        ended=True,
        objective="x",
        pursuit=pursuit,
    )


def _earlier(name: str, steps: tuple[Step, ...]) -> Case:
    return _case(steps, execution_id=name)


UNAVAILABLE = _broke("PlaceUnavailableError")
UNUSABLE = _broke("InputUnusableError")
LOST_BEAM = _broke("BeamLostError")


def test_a_compute_place_down_processes_the_scan_where_it_already_is() -> None:
    case = _pursued(_plan_that(processed=UNAVAILABLE), _pursuit())

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Propose)
    assert conclusion.grounds == "place-unavailable"
    assert conclusion.runs == (
        Run(
            "op-process",
            {"config": "tomocupy-19bm", "at": "19-bm", "input": SCANNED, "output": FRESH_REC},
        ),
    )


def test_a_destination_down_moves_the_scan_to_the_next_granted_place_instead() -> None:
    pursuit = _pursuit(compute=("alcf", "polaris"), places=("19-bm", "alcf", "polaris"))
    case = _pursued(_plan_that(moved=UNAVAILABLE), pursuit)

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Propose)
    assert conclusion.runs == (
        Run("op-move", {"path": SCANNED, "from": "19-bm", "to": "polaris"}),
        Run(
            "op-process",
            {"config": "tomocupy-19bm", "at": "polaris", "input": SCANNED, "output": FRESH_REC},
        ),
        Run("op-move", {"path": FRESH_REC, "from": "polaris", "to": "19-bm"}),
    )


def test_a_compute_place_not_granted_to_move_to_is_passed_over() -> None:
    pursuit = _pursuit(compute=("alcf", "polaris", "19-bm"), places=("19-bm", "alcf"))
    case = _pursued(_plan_that(processed=UNAVAILABLE), pursuit)

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Propose)
    assert [run.parameters["at"] for run in conclusion.runs] == ["19-bm"]


def test_a_place_an_earlier_round_found_down_is_not_tried_again() -> None:
    before = _earlier("exec-0", _plan_that(moved_to="polaris", processed=UNAVAILABLE))
    pursuit = _pursuit(
        before, compute=("alcf", "polaris", "19-bm"), places=("19-bm", "alcf", "polaris")
    )
    case = _pursued(_plan_that(processed=UNAVAILABLE), pursuit)

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Propose)
    assert conclusion.runs[-1].parameters["at"] == "19-bm"


def test_no_granted_place_left_refers_naming_the_kind() -> None:
    case = _pursued(_plan_that(processed=UNAVAILABLE), _pursuit(compute=("alcf",)))

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Refer)
    assert conclusion.grounds == "place-unavailable"


def test_a_place_down_before_any_scan_was_taken_refers() -> None:
    case = _pursued((_collect(UNAVAILABLE),), _pursuit())

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Refer)
    assert conclusion.grounds == "place-unavailable"


def test_a_later_try_finds_the_scan_through_a_plan_that_had_no_collect() -> None:
    retry = (_process("19-bm", UNAVAILABLE),)
    case = _pursued(retry, _pursuit(compute=("19-bm", "alcf")))

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Propose)
    assert conclusion.runs[0] == Run("op-move", {"path": SCANNED, "from": "19-bm", "to": "alcf"})


def _back(became: Outcome) -> Step:
    return _run(3, "op-move", {"path": RESULT, "from": "alcf", "to": "19-bm"}, became)


def test_a_move_back_that_found_home_unavailable_is_tried_again_alone() -> None:
    case = _pursued((*_plan_that(), _back(UNAVAILABLE)), _pursuit())

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Propose)
    assert conclusion.grounds == "place-unavailable"
    assert conclusion.runs == (Run("op-move", {"path": RESULT, "from": "alcf", "to": "19-bm"}),)


def test_a_failed_move_back_does_not_rule_the_beamline_out_as_a_compute_place() -> None:
    before = _earlier("exec-0", (*_plan_that(), _back(UNAVAILABLE)))
    pursuit = _pursuit(before, compute=("alcf", "19-bm"))
    case = _pursued(_plan_that(processed=UNAVAILABLE), pursuit)

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Propose)
    assert [run.parameters["at"] for run in conclusion.runs] == ["19-bm"]


def test_unusable_input_scans_again_into_a_fresh_folder() -> None:
    case = _pursued(_plan_that(processed=UNUSABLE), _pursuit())

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Propose)
    assert conclusion.grounds == "input-unusable"
    assert conclusion.runs == (
        Run("op-collect", {"config": "smoke-19bm", "at": "19-bm", "output": FRESH_SCAN}),
        Run("op-move", {"path": FRESH_SCAN, "from": "19-bm", "to": "alcf"}),
        Run(
            "op-process",
            {"config": "tomocupy-19bm", "at": "alcf", "input": FRESH_SCAN, "output": FRESH_REC},
        ),
        Run("op-move", {"path": FRESH_REC, "from": "alcf", "to": "19-bm"}),
    )


def test_a_scan_that_lost_beam_is_taken_again_into_a_fresh_folder_with_the_same_plan() -> None:
    case = _pursued((_collect(LOST_BEAM),), _pursuit())

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Propose)
    assert conclusion.grounds == "beam-lost"
    assert conclusion.runs[0] == Run(
        "op-collect", {"config": "smoke-19bm", "at": "19-bm", "output": FRESH_SCAN}
    )
    assert conclusion.runs[-1] == Run("op-move", {"path": FRESH_REC, "from": "alcf", "to": "19-bm"})
    assert "lost beam" in conclusion.said


def test_the_third_scan_to_lose_beam_in_a_pursuit_refers_with_the_history() -> None:
    first = _earlier("exec-0", (_collect(LOST_BEAM),))
    second = _earlier("exec-1", (_collect(LOST_BEAM),))
    case = _pursued((_collect(LOST_BEAM),), _pursuit(first, second))

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Refer)
    assert conclusion.grounds == "out-of-tries"
    assert "exec-0 beam-lost" in conclusion.said


def test_refused_access_refers_to_a_person_and_says_where() -> None:
    case = _pursued(_plan_that(moved=_broke("AccessRefusedError")), _pursuit())

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Refer)
    assert conclusion.grounds == "access-refused"
    assert "at alcf" in conclusion.said


def test_the_second_failure_of_a_kind_is_still_tried() -> None:
    before = _earlier("exec-0", _plan_that(processed=UNUSABLE))
    case = _pursued(_plan_that(processed=UNUSABLE), _pursuit(before))

    assert isinstance(_loaded().conclude(case), Propose)


def test_the_third_failure_of_a_kind_refers_with_the_history() -> None:
    first = _earlier("exec-0", _plan_that(processed=UNUSABLE))
    second = _earlier("exec-1", _plan_that(processed=UNUSABLE))
    case = _pursued(_plan_that(processed=UNUSABLE), _pursuit(first, second))

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Refer)
    assert conclusion.grounds == "out-of-tries"
    assert "exec-0 input-unusable at alcf" in conclusion.said
    assert f"{EXECUTION} input-unusable at alcf" in conclusion.said


def test_tries_are_counted_per_kind() -> None:
    first = _earlier("exec-0", _plan_that(moved_to="polaris", processed=UNAVAILABLE))
    second = _earlier("exec-1", _plan_that(processed=UNUSABLE))
    case = _pursued(_plan_that(processed=UNUSABLE), _pursuit(first, second))

    assert isinstance(_loaded().conclude(case), Propose)


def test_a_failure_with_no_pursuit_behind_it_refers_as_before() -> None:
    conclusion = _loaded().conclude(_case(_plan_that(processed=UNAVAILABLE)))

    assert isinstance(conclusion, Refer)
    assert conclusion.grounds is None


def test_a_cause_that_names_no_kind_refers_as_before() -> None:
    case = _pursued(_plan_that(processed=_broke("TransferRefusedError")), _pursuit())

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Refer)
    assert conclusion.grounds is None


def test_an_engine_that_failed_names_no_kind_and_refers() -> None:
    engine_failed = Outcome("Done", "Failed", None)
    case = _pursued(_plan_that(processed=engine_failed), _pursuit())

    assert isinstance(_loaded().conclude(case), Refer)


def test_a_cause_written_with_its_message_is_read_up_to_the_colon() -> None:
    old_style = _broke("PlaceUnavailableError: the endpoint answered offline")
    case = _pursued(_plan_that(processed=old_style), _pursuit())

    assert isinstance(_loaded().conclude(case), Propose)


def test_a_pursuit_at_another_beamline_is_not_tried_for() -> None:
    case = _pursued(_plan_that(processed=UNAVAILABLE), _pursuit(beamline="2-bm"))

    assert isinstance(_loaded().conclude(case), Abstain)


def test_a_clean_execution_is_processed_at_the_only_compute_place_the_pursuit_grants() -> None:
    pursuit = _pursuit(compute=("polaris",), places=("19-bm", "polaris"))
    case = _pursued((_collect(),), pursuit)

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Propose)
    assert conclusion.grounds is None
    assert conclusion.runs == (
        Run("op-collect", {"config": "smoke-19bm", "at": "19-bm", "output": FRESH_SCAN}),
        Run("op-move", {"path": FRESH_SCAN, "from": "19-bm", "to": "polaris"}),
        Run(
            "op-process",
            {"config": "tomocupy-19bm", "at": "polaris", "input": FRESH_SCAN, "output": FRESH_REC},
        ),
        Run("op-move", {"path": FRESH_REC, "from": "polaris", "to": "19-bm"}),
    )
    assert "alcf" not in conclusion.said


def test_a_clean_execution_granted_the_beamline_first_is_processed_there_with_no_move() -> None:
    case = _pursued((_collect(),), _pursuit(compute=("19-bm", "alcf")))

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Propose)
    assert conclusion.runs == (
        Run("op-collect", {"config": "smoke-19bm", "at": "19-bm", "output": FRESH_SCAN}),
        Run(
            "op-process",
            {"config": "tomocupy-19bm", "at": "19-bm", "input": FRESH_SCAN, "output": FRESH_REC},
        ),
    )


def test_a_clean_execution_passes_over_a_compute_place_not_granted_to_move_to() -> None:
    pursuit = _pursuit(compute=("polaris", "alcf"), places=("19-bm", "alcf"))
    case = _pursued((_collect(),), pursuit)

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Propose)
    assert conclusion.runs[2].parameters["at"] == "alcf"


def test_a_clean_execution_in_a_pursuit_granting_no_usable_compute_place_refers() -> None:
    pursuit = _pursuit(compute=("polaris",), places=("19-bm", "alcf"))
    case = _pursued((_collect(),), pursuit)

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Refer)
    assert "polaris" in conclusion.said


def test_a_clean_execution_in_a_pursuit_granting_no_compute_place_at_all_refers() -> None:
    case = _pursued((_collect(),), _pursuit(compute=()))

    conclusion = _loaded().conclude(case)

    assert isinstance(conclusion, Refer)
    assert "none at all" in conclusion.said
