"""The profile that proposes a whole plan, and how it reads that plan's execution.

`infra/thinking/chain.py` is the first thing here whose proposal is more
than one run, so it is the first whose output becomes a procedure of
several steps once a pursuit composes it. It sits outside `src`, loaded
by a dotted path, so nothing else here would notice it breaking.

The plan is checked whole rather than run by run. Each run's paths have
to agree with the others', because a procedure built from a plan has
nowhere to carry a value from one step to the next, and a plan whose
move named a folder the scan never wrote would be accepted by the keeper
and fail at the far end of a transfer.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from tests._fakes import RecordingKeeper, a_question
from thinker.__main__ import concluding_for
from thinker.case import Address, Case, Dataset, Outcome, Reading, Step
from thinker.conclusions import Abstain, Propose, Refer, Run, Stop
from thinker.config import ThinkerConfig
from thinker.think import think

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from thinker.seams import Concluding

THINKING = Path(__file__).resolve().parents[1] / "infra" / "thinking"
PROFILE = "chain:inference"

EXECUTION = "01a0f82d-21ef-7050-b28f-5251a1e83f5b"
"""The execution the question is about, as an id in the shape the record writes them."""

SCANNED = f"data/runs/{EXECUTION}/"
PROCESSED = f"analysis/runs/{EXECUTION}_rec/"

OPERATIONS: dict[str, list[dict[str, object]]] = {
    "collect": [
        {"operation_id": "op-collect", "name": "collect", "status": "Active"},
        {"operation_id": "op-collect-old", "name": "collect", "status": "Retired"},
    ],
    "move": [{"operation_id": "op-move", "name": "move", "status": "Active"}],
    "process": [
        {"operation_id": "op-process", "name": "process", "status": "Active"},
        {"operation_id": "op-process-old", "name": "process", "status": "Retired"},
    ],
}
"""What the record holds under each name, a retired definition beside two of them."""

DONE = Outcome("Done", "Completed", None)


def _record(
    *,
    beamline: str = "19-bm",
    named: Mapping[str, Sequence[Mapping[str, object]]] | None = None,
) -> RecordingKeeper:
    return RecordingKeeper(
        walked={"execution_id": EXECUTION, "beamline": beamline, "steps": []},
        named=OPERATIONS if named is None else named,
    )


def _loaded(record: RecordingKeeper | None = None) -> Concluding:
    sys.path.insert(0, str(THINKING))
    try:
        return concluding_for(
            ThinkerConfig(base_url="https://keeper.example", token="t", inference_profile=PROFILE),
            gathering=record if record is not None else _record(),
        )
    finally:
        sys.path.remove(str(THINKING))


def _run(
    index: int,
    operation_id: str,
    parameters: Mapping[str, Any],
    *,
    became: Outcome | None = DONE,
    produced: tuple[Dataset, ...] = (),
) -> Step:
    return Step(
        index=index,
        step_id=f"step-{index}",
        asked={"kind": "run", "operation_id": operation_id, "parameters": dict(parameters)},
        became=became,
        produced=produced,
    )


def _set(index: int, *, became: Outcome | None = DONE) -> Step:
    return Step(
        index=index,
        step_id=f"step-{index}",
        asked={"kind": "set", "record": "19bmSoft:aero:m1", "to": 5.0},
        became=became,
    )


def _case(*steps: Step, ended: bool = True, objective: str | None = "process one scan") -> Case:
    return Case(
        execution_id=EXECUTION,
        procedure="a plan",
        steps=steps,
        ended=ended,
        objective=objective,
    )


def _output(value: str = f"alcf:{PROCESSED}") -> Dataset:
    return Dataset(dataset_id="ds-rec", addresses=(Address(scheme="place", value=value),))


def _plan_ran(
    *,
    move: Outcome = DONE,
    process: Outcome = DONE,
    process_id: str = "op-process",
    output: tuple[Dataset, ...] = (),
) -> Case:
    """The execution of the plan this profile proposes, every step reported."""
    return _case(
        _run(0, "op-collect", {"config": "smoke-19bm", "at": "19-bm", "output": SCANNED}),
        _run(1, "op-move", {"path": SCANNED, "from": "19-bm", "to": "alcf"}, became=move),
        _run(
            2,
            process_id,
            {"config": "tomocupy-19bm", "at": "alcf", "input": SCANNED, "output": PROCESSED},
            became=process,
            produced=output,
        ),
    )


def _proposed(thinking: Concluding, case: Case) -> Propose:
    said = thinking.conclude(case)
    assert isinstance(said, Propose), f"expected a plan, got {said}"
    return said


def test_the_shipped_profile_loads_by_the_dotted_path_a_deployment_writes() -> None:
    assert _loaded() is not None


def test_a_clean_execution_at_the_beamline_is_answered_with_collect_move_process_and_back() -> None:
    said = _proposed(_loaded(), _case(_set(0)))

    assert said.runs == (
        Run("op-collect", {"config": "smoke-19bm", "at": "19-bm", "output": SCANNED}),
        Run("op-move", {"path": SCANNED, "from": "19-bm", "to": "alcf"}),
        Run(
            "op-process",
            {"config": "tomocupy-19bm", "at": "alcf", "input": SCANNED, "output": PROCESSED},
        ),
        Run("op-move", {"path": PROCESSED, "from": "alcf", "to": "19-bm"}),
    )


def test_the_processing_reads_the_folder_the_scan_wrote_and_the_move_carried() -> None:
    """The one agreement between runs that nothing downstream can repair."""
    collect, move, process, _back = _proposed(_loaded(), _case(_set(0))).runs

    assert collect.parameters["output"] == move.parameters["path"] == process.parameters["input"]
    assert move.parameters["to"] == process.parameters["at"]


def test_the_move_back_carries_the_folder_the_processing_wrote_to_the_beamline() -> None:
    """A move keeps a path at both ends, so the result is named at alcf as it is to be at home."""
    _collect, move, process, back = _proposed(_loaded(), _case(_set(0))).runs

    assert back.parameters["path"] == process.parameters["output"]
    assert (back.parameters["from"], back.parameters["to"]) == (process.parameters["at"], "19-bm")
    assert back.parameters["from"] == move.parameters["to"]


def test_scans_and_results_land_in_the_folders_the_archive_keeps_them_in() -> None:
    collect, _move, process, _back = _proposed(_loaded(), _case(_set(0))).runs

    assert str(collect.parameters["output"]).startswith("data/")
    assert str(process.parameters["output"]).startswith("analysis/")


def test_a_plan_cites_the_active_operation_under_each_name_and_never_a_retired_one() -> None:
    """A run citing a retired operation is refused, so the plan would never be recorded."""
    said = _proposed(_loaded(), _case(_set(0)))

    assert [run.operation_id for run in said.runs] == [
        "op-collect",
        "op-move",
        "op-process",
        "op-move",
    ]


@pytest.mark.parametrize(
    "named",
    [
        {**OPERATIONS, "move": []},
        {**OPERATIONS, "move": [{"operation_id": "op-move", "status": "Retired"}]},
        {
            **OPERATIONS,
            "move": [
                {"operation_id": "op-move", "status": "Active"},
                {"operation_id": "op-move-2", "status": "Active"},
            ],
        },
    ],
    ids=["none", "only-retired", "two-active"],
)
def test_a_name_without_exactly_one_active_operation_is_referred_rather_than_guessed(
    named: Mapping[str, Sequence[Mapping[str, object]]],
) -> None:
    said = _loaded(_record(named=named)).conclude(_case(_set(0)))

    assert isinstance(said, Refer)
    assert "move has" in said.said


def test_an_execution_at_another_beamline_is_abstained_on_rather_than_answered() -> None:
    said = _loaded(_record(beamline="2-bm")).conclude(_case(_set(0)))

    assert isinstance(said, Abstain)
    assert "2-bm" in said.said


def test_a_broken_step_is_referred_before_the_record_is_asked_anything() -> None:
    record = _record(beamline="2-bm")

    said = _loaded(record).conclude(_case(_set(0, became=Outcome("Broken", None, "OSError"))))

    assert isinstance(said, Refer)


def test_a_run_whose_engine_failed_is_referred_though_its_driver_returned() -> None:
    said = _loaded().conclude(_plan_ran(process=Outcome("Done", "Failed", None)))

    assert isinstance(said, Refer)


def test_an_open_execution_with_steps_unreached_is_abstained_on() -> None:
    said = _loaded().conclude(_case(_set(0), _set(1, became=None), ended=False))

    assert isinstance(said, Abstain)


def test_a_closed_execution_with_steps_unreached_is_referred() -> None:
    said = _loaded().conclude(_case(_set(0), _set(1, became=None), ended=True))

    assert isinstance(said, Refer)


@pytest.mark.parametrize(
    "became",
    [
        Outcome("Refused", None, None),
        Outcome("Skipped", None, None),
        Outcome("HandedOff", "Running", None),
        Outcome("HandedOff", None, None),
    ],
    ids=["refused", "skipped", "handed-off-running", "handed-off-unheard"],
)
def test_a_step_that_did_not_finish_is_referred_rather_than_read_as_an_ending(
    became: Outcome,
) -> None:
    said = _loaded().conclude(_plan_ran(move=became))

    assert isinstance(said, Refer)
    assert "step 1" in said.said


def test_a_step_left_going_elsewhere_counts_as_finished_once_its_engine_completed() -> None:
    """The reading a conductor makes before it walks on from such a step."""
    said = _loaded().conclude(_plan_ran(move=Outcome("HandedOff", "Completed", None)))

    assert isinstance(said, Stop)


def test_an_execution_whose_last_run_was_a_process_ends_the_chain() -> None:
    said = _loaded().conclude(_plan_ran(output=(_output(),)))

    assert isinstance(said, Stop)


def test_a_process_cited_by_a_retired_id_still_ends_the_chain() -> None:
    """A step walked before its operation was redefined cites the id it ran under."""
    said = _loaded().conclude(_plan_ran(process_id="op-process-old"))

    assert isinstance(said, Stop)


def test_the_stop_says_custody_lists_the_output_the_process_named() -> None:
    said = _loaded().conclude(_plan_ran(output=(_output(),)))

    assert isinstance(said, Stop)
    assert f"Custody lists its output at alcf:{PROCESSED}." in said.said


def test_an_output_custody_has_not_listed_yet_is_reported_and_does_not_hold_the_stop() -> None:
    """Custody looks about once a minute, and the question is asked within moments."""
    said = _loaded().conclude(_plan_ran(output=(_output("alcf:analysis/runs/somewhere-else/"),)))

    assert isinstance(said, Stop)
    assert f"does not list its output at alcf:{PROCESSED} yet" in said.said


def test_the_stop_counts_what_every_step_produced_not_only_the_process() -> None:
    case = _plan_ran(output=(_output(),))
    scan = Dataset(dataset_id="ds-scan", addresses=(Address(scheme="file", value="/d/a.h5"),))
    collected = Step(
        index=0, step_id="step-0", asked=case.steps[0].asked, became=DONE, produced=(scan,)
    )

    said = _loaded().conclude(_case(collected, *case.steps[1:]))

    assert isinstance(said, Stop)
    assert "produced 2 datasets" in said.said


def test_a_chain_ended_with_no_objective_is_abstained_on_rather_than_stopped() -> None:
    """A case given no objective has nothing for a stop to say was met."""
    ended = _plan_ran(output=(_output(),))

    said = _loaded().conclude(_case(*ended.steps, objective=None))

    assert isinstance(said, Abstain)


def test_the_profile_stops_on_the_execution_of_the_very_plan_it_proposed() -> None:
    """The round trip a pursuit makes: what was proposed, composed and run comes back."""
    thinking = _loaded()
    proposed = _proposed(thinking, _case(_set(0))).runs

    walked = _case(
        *(_run(index, run.operation_id, run.parameters) for index, run in enumerate(proposed))
    )

    assert isinstance(thinking.conclude(walked), Stop)


def test_the_plan_reaches_the_keeper_as_one_proposal_of_four_runs() -> None:
    """Through the core's own loop, so the plan is shown to leave as it was concluded."""
    record = _record()
    record.answers = Reading(
        execution_id=EXECUTION,
        procedure="a rotation check",
        asked=(("step-0", {"kind": "set", "record": "19bmSoft:aero:m1", "to": 5.0}),),
        became={"step-0": DONE},
        pinned={},
        produced={},
        ended=True,
    )

    thought = think(
        a_question(execution_id=EXECUTION, objective="process one scan"),
        observing=record,
        advising=record,
        concluding=_loaded(record),
    )

    assert [[run.operation_id for run in plan] for plan in record.proposed] == [
        ["op-collect", "op-move", "op-process", "op-move"]
    ]
    assert thought.proposal_id == record.proposal_id


def _returned(path: str = PROCESSED, *, produced: tuple[Dataset, ...] = ()) -> Case:
    """The plan's execution with the move back after the process."""
    ran = _plan_ran(output=(_output(),))
    back = _run(3, "op-move", {"path": path, "from": "alcf", "to": "19-bm"}, produced=produced)
    return _case(*ran.steps, back)


def test_an_execution_ending_on_the_move_back_of_the_processed_folder_ends_the_chain() -> None:
    said = _loaded().conclude(_returned())

    assert isinstance(said, Stop)
    assert "the move back of what a process wrote" in said.said


def test_the_stop_says_whether_custody_lists_the_copy_carried_home() -> None:
    home = _output(f"19-bm:{PROCESSED}")

    listed = _loaded().conclude(_returned(produced=(home,)))
    unlisted = _loaded().conclude(_returned())

    assert f"Custody lists the copy carried home at 19-bm:{PROCESSED}." in listed.said
    assert f"does not list the copy carried home at 19-bm:{PROCESSED} yet" in unlisted.said


def test_a_move_home_of_some_other_folder_after_a_process_does_not_end_the_chain() -> None:
    said = _loaded().conclude(_returned("analysis/runs/somebody-elses/"))

    assert isinstance(said, Propose)
