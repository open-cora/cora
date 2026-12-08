"""A thinking answers a pursuit's question knowing the pursuit: its grants and its history."""

from __future__ import annotations

from tests._fakes import RecordingKeeper, ScriptedInference, a_question, a_reading
from thinker.case import Outcome
from thinker.pursuit import Pursuit, Round
from thinker.think import think

ASKED = "inquiry-3"


def _a_pursuit(*rounds: Round) -> Pursuit:
    return Pursuit(
        pursuit_id="pur-1",
        goal="reconstruct the sample",
        beamline="19-bm",
        status="Running",
        scopes=("19bm:TomoScan:",),
        places=("19-bm", "alcf"),
        compute_places=("alcf", "19-bm"),
        budget={"Rounds": 8},
        spent={"Rounds": len(rounds)},
        rounds=rounds,
    )


def _closed(index: int, observed: str, dispatched: str) -> Round:
    return Round(
        index=index,
        execution_id=observed,
        inquiry_id=f"inquiry-{index + 1}",
        outcome="Advanced",
        dispatched_id=dispatched,
    )


THREE_ROUNDS = _a_pursuit(
    _closed(0, "exec-0", "exec-1"),
    _closed(1, "exec-1", "exec-2"),
    Round(index=2, execution_id="exec-2", inquiry_id=ASKED, outcome=None, dispatched_id=None),
)

BROKE = Outcome(reported="Broke", engine_state=None, cause="PlaceUnavailableError")


def _thought_through(keeper: RecordingKeeper) -> ScriptedInference:
    inference = ScriptedInference()
    think(
        a_question(inquiry_id=ASKED, execution_id="exec-2"),
        observing=keeper,
        advising=keeper,
        concluding=inference,
    )
    return inference


def test_the_pursuit_is_looked_up_by_the_question_being_answered() -> None:
    keeper = RecordingKeeper(pursues=THREE_ROUNDS)

    _thought_through(keeper)

    assert keeper.pursued == [ASKED]


def test_the_case_carries_the_pursuit_and_what_it_grants() -> None:
    keeper = RecordingKeeper(pursues=THREE_ROUNDS)

    seen = _thought_through(keeper).saw[0].pursuit

    assert seen is not None
    assert (seen.places, seen.compute_places) == (("19-bm", "alcf"), ("alcf", "19-bm"))


def test_each_earlier_round_carries_the_case_of_the_execution_it_observed() -> None:
    keeper = RecordingKeeper(
        pursues=THREE_ROUNDS,
        executions={
            "exec-0": a_reading(execution_id="exec-0", became=("Done",)),
            "exec-1": a_reading(execution_id="exec-1", became=("Done", BROKE)),
        },
    )

    seen = _thought_through(keeper).saw[0].pursuit

    assert seen is not None
    earlier = [turn.observed for turn in seen.earlier()]
    assert [case.execution_id for case in earlier if case is not None] == ["exec-0", "exec-1"]
    assert earlier[1] is not None
    assert earlier[1].steps[1].became == BROKE


def test_the_questions_own_round_carries_no_second_copy_of_its_case() -> None:
    keeper = RecordingKeeper(pursues=THREE_ROUNDS)

    seen = _thought_through(keeper).saw[0].pursuit

    assert seen is not None
    assert seen.rounds[-1].observed is None
    assert keeper.reads == ["exec-2", "exec-0", "exec-1"]


def test_a_question_no_pursuit_put_reads_only_its_own_execution() -> None:
    keeper = RecordingKeeper()

    inference = _thought_through(keeper)

    assert inference.saw[0].pursuit is None
    assert keeper.reads == ["exec-2"]


def test_the_boundary_counts_the_questions_execution_and_not_the_history() -> None:
    keeper = RecordingKeeper(
        pursues=THREE_ROUNDS,
        answers=a_reading(execution_id="exec-2", became=("Done", None)),
        executions={"exec-0": a_reading(execution_id="exec-0", became=("Done", "Done", "Done"))},
    )

    _thought_through(keeper)

    _inquiry, _conclusion, boundary, _proposal = keeper.answered[0]
    assert boundary.observed_step_count == 1


def test_earlier_rounds_are_the_closed_ones_whether_or_not_their_cases_are_read() -> None:
    assert [turn.index for turn in THREE_ROUNDS.earlier()] == [0, 1]
