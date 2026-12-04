"""Pairing what a procedure asked for with what the record says became of it."""

from __future__ import annotations

import pytest

from tests._fakes import a_reading, an_ending
from thinker.case import Address, Case, Dataset, MismatchedCaseError, Outcome, Reading, assemble


def _assembled(
    *,
    asked: tuple[tuple[str, dict[str, object]], ...],
    became: dict[str, Outcome | str | None],
    pinned: dict[str, dict[str, object]] | None = None,
    produced: dict[str, tuple[Dataset, ...]] | None = None,
    ended: bool = True,
    objective: str | None = None,
):
    """A case from the two halves, with a bare word standing for an outcome.

    Every check here is about the join, the counting or the refusal, and
    none of them is about which words an outcome carries, so they name the
    one word they are about and `an_ending` supplies the rest.
    """
    return assemble(
        Reading(
            execution_id="exec-1",
            procedure="a scan",
            asked=asked,
            became={step_id: an_ending(value) for step_id, value in became.items()},
            pinned=pinned or {},
            produced=produced or {},
            ended=ended,
        ),
        objective=objective,
    )


def _reported(case: Case) -> list[str | None]:
    """The driver's word per step, in the procedure's order."""
    return [None if step.became is None else step.became.reported for step in case.steps]


def test_assemble_pairs_each_step_with_the_outcome_reported_against_it() -> None:
    case = _assembled(
        asked=(("s1", {"kind": "set"}), ("s2", {"kind": "run"})),
        became={"s1": "Done", "s2": "Broken"},
    )
    assert [(step.step_id, step.became) for step in case.steps] == [
        ("s1", Outcome(reported="Done", engine_state=None, cause=None)),
        ("s2", Outcome(reported="Broken", engine_state=None, cause=None)),
    ]


def test_assemble_joins_by_id_rather_than_by_position() -> None:
    """The check the whole signature exists for.

    A record that came back in a different order from the procedure would
    pair every step with the wrong outcome under a positional join, and
    would say nothing while doing it.
    """
    case = _assembled(
        asked=(("s1", {"kind": "set"}), ("s2", {"kind": "run"})),
        became={"s2": "Broken", "s1": "Done"},
    )
    assert _reported(case) == ["Done", "Broken"]


def test_assemble_numbers_steps_in_the_procedures_order() -> None:
    case = _assembled(
        asked=(("c", {}), ("a", {}), ("b", {})),
        became={},
    )
    assert [(step.index, step.step_id) for step in case.steps] == [(0, "c"), (1, "a"), (2, "b")]


def test_assemble_keeps_a_step_the_record_says_nothing_about() -> None:
    """The ordinary shape of a run that stopped early, not an error."""
    case = _assembled(
        asked=(("s1", {}), ("s2", {}), ("s3", {})),
        became={"s1": "Done"},
    )
    assert _reported(case) == ["Done", None, None]


def test_assemble_passes_the_procedures_own_description_through_unchanged() -> None:
    declared: dict[str, object] = {"kind": "run", "operation_id": "p-9", "scopes": ["motor:x"]}
    case = _assembled(asked=(("s1", declared),), became={"s1": "Done"})
    assert case.steps[0].asked == declared


def test_assemble_refuses_an_outcome_reported_against_no_step() -> None:
    with pytest.raises(MismatchedCaseError, match="does not list"):
        _assembled(asked=(("s1", {}),), became={"s1": "Done", "ghost": "Done"})


def test_assemble_names_every_orphaned_step_in_its_refusal() -> None:
    """A message naming one of three sends a reader looking for one problem."""
    with pytest.raises(MismatchedCaseError) as refusal:
        _assembled(asked=(("s1", {}),), became={"x": "Done", "y": "Done", "z": "Done"})
    assert "x, y, z" in str(refusal.value)


def test_assemble_joins_pinned_settings_onto_the_step_they_cite_and_no_other() -> None:
    """By id, as an outcome is joined.

    Only the second step was pinned, so a join by position would hand its
    settings to the first, which names no setup at all.
    """
    case = _assembled(
        asked=(("s1", {"kind": "set"}), ("s2", {"kind": "run"})),
        became={"s1": "Done", "s2": "Done"},
        pinned={"s2": {"NumAngles": 16}},
    )
    assert [step.pinned for step in case.steps] == [None, {"NumAngles": 16}]


def test_assemble_refuses_settings_pinned_to_no_step() -> None:
    """A pin is the record citing a step, so one naming nothing is two executions."""
    with pytest.raises(MismatchedCaseError, match="ghost"):
        _assembled(
            asked=(("s1", {}),),
            became={"s1": "Done"},
            pinned={"ghost": {"NumAngles": 16}},
        )


SCAN = Dataset(dataset_id="ds-1", addresses=(Address(scheme="place", value="alcf:runs/x/"),))


def test_assemble_joins_what_a_step_produced_onto_that_step_and_no_other() -> None:
    """By id, as an outcome is joined.

    Only the second step produced anything, so a join by position would
    hand its dataset to the first, which drove a motor and filed nothing.
    """
    case = _assembled(
        asked=(("s1", {"kind": "set"}), ("s2", {"kind": "run"})),
        became={"s1": "Done", "s2": "Done"},
        produced={"s2": (SCAN,)},
    )
    assert [step.produced for step in case.steps] == [(), (SCAN,)]


def test_assemble_refuses_a_dataset_produced_by_no_step() -> None:
    """A dataset is the record citing a step, so one naming nothing is two executions."""
    with pytest.raises(MismatchedCaseError, match="ghost"):
        _assembled(
            asked=(("s1", {}),),
            became={"s1": "Done"},
            produced={"ghost": (SCAN,)},
        )


def test_assemble_carries_the_objective_it_was_given() -> None:
    case = _assembled(asked=(("s1", {}),), became={}, objective="find the edge")
    assert case.objective == "find the edge"


def test_assemble_leaves_the_objective_empty_when_the_caller_gave_none() -> None:
    assert _assembled(asked=(("s1", {}),), became={}).objective is None


def test_unreached_returns_only_the_steps_with_no_outcome() -> None:
    case = _assembled(
        asked=(("s1", {}), ("s2", {}), ("s3", {})),
        became={"s1": "Done", "s3": "Skipped"},
    )
    assert [step.step_id for step in case.unreached()] == ["s2"]


def test_unreached_is_empty_when_every_step_reported() -> None:
    case = _assembled(asked=(("s1", {}),), became={"s1": "Refused"})
    assert case.unreached() == ()


def test_ran_to_the_end_is_true_when_every_step_has_an_outcome() -> None:
    case = _assembled(asked=(("s1", {}), ("s2", {})), became={"s1": "Done", "s2": "Done"})
    assert case.ran_to_the_end()


def test_ran_to_the_end_ignores_which_outcome_each_step_got() -> None:
    """A procedure whose every step was refused still reached its last one."""
    case = _assembled(asked=(("s1", {}), ("s2", {})), became={"s1": "Refused", "s2": "Broken"})
    assert case.ran_to_the_end()


def test_ran_to_the_end_is_false_when_a_step_reported_nothing() -> None:
    case = _assembled(asked=(("s1", {}), ("s2", {})), became={"s1": "Done"})
    assert not case.ran_to_the_end()


def test_ran_to_the_end_and_ended_answer_different_questions() -> None:
    """An execution closed early has outcomes for only some of its steps.

    Collapsing the two would make a thinker read a run that was stopped as
    a run that finished, which is the reading the case type exists to make
    hard.
    """
    stopped = _assembled(asked=(("s1", {}), ("s2", {})), became={"s1": "Done"}, ended=True)
    assert stopped.ended
    assert not stopped.ran_to_the_end()

    walked = _assembled(
        asked=(("s1", {}), ("s2", {})), became={"s1": "Done", "s2": "Done"}, ended=False
    )
    assert not walked.ended
    assert walked.ran_to_the_end()


def test_boundary_counts_only_the_steps_the_record_covered() -> None:
    """The numerator of the observation boundary. A step with no outcome
    is not observed, which is the same rule `unreached` states read from
    the other end."""
    case = assemble(a_reading(became=("Done", None, "Done")))

    assert case.boundary().observed_step_count == 2


def test_boundary_carries_the_records_word_for_whether_it_was_closed() -> None:
    """Two facts rather than one, because an execution can be closed with
    steps nobody reported on, and one with an outcome against every step
    has not necessarily been closed."""
    assert assemble(a_reading(ended=False)).boundary().execution_ended is False
    assert assemble(a_reading(ended=True)).boundary().execution_ended is True


def test_boundary_of_a_record_covering_nothing_is_zero_rather_than_absent() -> None:
    """Zero is a real reading: an execution nothing has reported against
    is exactly what a thinker asked early has in front of it."""
    case = assemble(a_reading(became=(None, None)))

    assert case.boundary().observed_step_count == 0
