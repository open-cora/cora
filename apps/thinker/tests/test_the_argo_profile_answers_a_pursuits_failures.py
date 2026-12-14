"""The Argo profile inside a pursuit: what it is shown, what it asks, and what it refers unasked.

The rules being held, all from the profile's own docstring: a failure is
asked about only when a pursuit asked the question and the cause names a
kind something can be tried for; refused access and a third failure of one
kind are referred without asking; the pursuit's grants and history reach
the prompt; an answer to a failure carries the kind as its grounds; and a
plan may name only operations some execution here already ran.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from thinker.case import Case, Outcome, Step
from thinker.conclusions import Abstain, Propose, Refer, Run
from thinker.pursuit import Pursuit, Round

THINKING = Path(__file__).resolve().parents[1] / "infra" / "thinking"
if str(THINKING) not in sys.path:
    sys.path.insert(0, str(THINKING))

from argo import Argo, NotAnAnswerError  # noqa: E402

EXECUTION = "exec-now"
COLLECT = "op-collect"
MOVE = "op-move"
PROCESS = "op-process"

DONE = Outcome("Done", "Completed", None)
UNAVAILABLE = Outcome("Broken", None, "PlaceUnavailableError")
UNUSABLE = Outcome("Broken", None, "InputUnusableError")
LOST_BEAM = Outcome("Broken", None, "BeamLostError")
REFUSED = Outcome("Broken", None, "AccessRefusedError")


@dataclass
class CannedGateway:
    """Answers every request with one body, and keeps what it was sent."""

    payload: Any
    sent: list[Mapping[str, Any]] = field(default_factory=list[Mapping[str, Any]])

    def post(self, url: str, *, json: Any = None, timeout: float | None = None) -> Any:
        _ = (url, timeout)
        self.sent.append(json or {})
        return _Answer(self.payload)


@dataclass
class _Answer:
    payload: Any
    status_code: int = 200

    def json(self) -> Any:
        return self.payload


@dataclass
class CannedRecord:
    """The record, keeping which operation schemas it was asked for."""

    schemas_asked: list[str] = field(default_factory=list[str])

    def execution(self, execution_id: str) -> Mapping[str, Any]:
        _ = execution_id
        return {"beamline": "19-bm", "steps": []}

    def operation_schema(self, operation_id: str) -> Mapping[str, Any]:
        self.schemas_asked.append(operation_id)
        return {"title": operation_id}

    def datasets(self, step_id: str) -> list[Mapping[str, Any]]:
        _ = step_id
        return []

    def operations(self, name: str) -> list[Mapping[str, Any]]:
        _ = name
        return []


def _said(word: str, **extra: Any) -> dict[str, str]:
    return {"response": json.dumps({"conclusion": word, "reason": "because", **extra})}


def _argo(body: Any, record: CannedRecord | None = None) -> tuple[Argo, CannedGateway]:
    gateway = CannedGateway(payload=body)
    thinking = Argo(
        url="https://gateway.example/chat",
        user="svcexample",
        model="gpt4o",
        gathering=record,
        http=gateway,
    )
    return thinking, gateway


def _step(index: int, operation: str, parameters: Mapping[str, Any], became: Outcome) -> Step:
    return Step(
        index=index,
        step_id=f"step-{index}",
        asked={"kind": "run", "operation_id": operation, "parameters": dict(parameters)},
        became=became,
    )


def _plan(*, processed: Outcome = DONE, collected: Outcome = DONE) -> tuple[Step, ...]:
    return (
        _step(0, COLLECT, {"at": "19-bm", "output": "runs/a/"}, collected),
        _step(1, MOVE, {"path": "runs/a/", "from": "19-bm", "to": "alcf"}, DONE),
        _step(2, PROCESS, {"at": "alcf", "input": "runs/a/"}, processed),
    )


def _case(
    steps: tuple[Step, ...], *, execution_id: str = EXECUTION, pursuit: Pursuit | None = None
) -> Case:
    return Case(
        execution_id=execution_id,
        procedure="a plan",
        steps=steps,
        ended=True,
        objective="reconstruct",
        pursuit=pursuit,
    )


def _pursuit(*earlier: Case) -> Pursuit:
    rounds = tuple(
        Round(index, seen.execution_id, f"inq-{index}", "Advanced", "next", observed=seen)
        for index, seen in enumerate(earlier)
    )
    return Pursuit(
        pursuit_id="pur-1",
        goal="reconstruct the sample",
        beamline="19-bm",
        status="Running",
        scopes=(),
        places=("19-bm", "alcf"),
        compute_places=("alcf", "19-bm"),
        budget={"Rounds": 8},
        spent={"Rounds": len(rounds) + 1},
        rounds=(*rounds, Round(len(rounds), EXECUTION, "inq-now", None, None)),
    )


def _pursued(steps: tuple[Step, ...], *earlier: Case) -> Case:
    return _case(steps, pursuit=_pursuit(*earlier))


def _prompt(gateway: CannedGateway) -> dict[str, Any]:
    return json.loads(gateway.sent[0]["messages"][1]["content"])


ELSEWHERE = {"at": "19-bm", "input": "runs/a/"}


def test_a_place_down_inside_a_pursuit_is_asked_and_answered_on_that_kind() -> None:
    thinking, gateway = _argo(_said("propose", parameters=ELSEWHERE))

    said = thinking.conclude(_pursued(_plan(processed=UNAVAILABLE)))

    assert len(gateway.sent) == 1
    assert isinstance(said, Propose)
    assert said.grounds == "place-unavailable"
    assert said.runs == (Run(PROCESS, ELSEWHERE),)


def test_any_word_answered_to_a_failure_carries_the_kind_as_grounds() -> None:
    thinking, _ = _argo(_said("abstain"))

    said = thinking.conclude(_pursued(_plan(processed=UNUSABLE)))

    assert isinstance(said, Abstain)
    assert said.grounds == "input-unusable"


def test_a_scan_that_lost_beam_is_asked_about_and_answered_as_beam_lost() -> None:
    thinking, gateway = _argo(_said("abstain"))

    said = thinking.conclude(_pursued(_plan(collected=LOST_BEAM)))

    assert len(gateway.sent) == 1
    assert _prompt(gateway)["steps"][0]["failed_as"] == "beam-lost"
    assert said.grounds == "beam-lost"


def test_refused_access_is_referred_without_asking_a_model() -> None:
    thinking, gateway = _argo(_said("propose", parameters=ELSEWHERE))

    said = thinking.conclude(_pursued(_plan(processed=REFUSED)))

    assert isinstance(said, Refer)
    assert said.grounds == "access-refused"
    assert gateway.sent == []


def test_a_cause_naming_no_kind_inside_a_pursuit_is_referred_without_asking() -> None:
    thinking, gateway = _argo(_said("propose", parameters=ELSEWHERE))
    unclassified = Outcome("Broken", None, "TransferRefusedError")

    said = thinking.conclude(_pursued(_plan(processed=unclassified)))

    assert isinstance(said, Refer)
    assert said.grounds is None
    assert gateway.sent == []


def test_the_second_failure_of_a_kind_is_still_asked() -> None:
    thinking, gateway = _argo(_said("abstain"))
    before = _case(_plan(processed=UNUSABLE), execution_id="exec-0")

    thinking.conclude(_pursued(_plan(processed=UNUSABLE), before))

    assert len(gateway.sent) == 1


def test_the_third_failure_of_a_kind_is_referred_unasked_with_the_history() -> None:
    thinking, gateway = _argo(_said("propose", parameters=ELSEWHERE))
    first = _case(_plan(processed=UNUSABLE), execution_id="exec-0")
    second = _case(_plan(processed=UNUSABLE), execution_id="exec-1")

    said = thinking.conclude(_pursued(_plan(processed=UNUSABLE), first, second))

    assert isinstance(said, Refer)
    assert said.grounds == "out-of-tries"
    assert "exec-0 input-unusable" in said.said
    assert f"{EXECUTION} input-unusable" in said.said
    assert gateway.sent == []


def test_the_prompt_carries_what_the_pursuit_grants_and_has_spent() -> None:
    thinking, gateway = _argo(_said("abstain"))

    thinking.conclude(_pursued(_plan(processed=UNAVAILABLE)))

    shown = _prompt(gateway)["pursuit"]
    assert shown["places"] == ["19-bm", "alcf"]
    assert shown["compute_places"] == ["alcf", "19-bm"]
    assert (shown["budget"], shown["spent"]) == ({"Rounds": 8}, {"Rounds": 1})
    assert shown["tries_per_kind_of_failure"] == 2


def test_the_broken_step_is_shown_with_the_kind_its_cause_names() -> None:
    thinking, gateway = _argo(_said("abstain"))

    thinking.conclude(_pursued(_plan(processed=UNAVAILABLE)))

    steps = _prompt(gateway)["steps"]
    assert steps[2]["failed_as"] == "place-unavailable"
    assert "failed_as" not in steps[0]


def test_each_earlier_round_is_shown_with_the_steps_it_observed() -> None:
    thinking, gateway = _argo(_said("abstain"))
    before = _case(_plan(processed=UNUSABLE), execution_id="exec-0")

    thinking.conclude(_pursued(_plan(processed=UNAVAILABLE), before))

    [earlier] = _prompt(gateway)["pursuit"]["earlier_rounds"]
    assert earlier["execution_id"] == "exec-0"
    assert earlier["steps"][2]["failed_as"] == "input-unusable"


def test_a_clean_run_inside_a_pursuit_is_asked_with_the_pursuit_and_no_grounds() -> None:
    thinking, gateway = _argo(_said("abstain"))

    said = thinking.conclude(_pursued(_plan()))

    assert "pursuit" in _prompt(gateway)
    assert said.grounds is None


def test_a_question_no_pursuit_put_is_shown_no_pursuit() -> None:
    thinking, gateway = _argo(_said("abstain"))

    thinking.conclude(_case(_plan()))

    assert "pursuit" not in _prompt(gateway)


def test_a_plan_of_several_runs_is_proposed_in_the_order_given() -> None:
    moved = {"path": "runs/a/", "from": "19-bm", "to": "19-bm"}
    runs = [
        {"operation_id": COLLECT, "parameters": {"at": "19-bm", "output": "runs/b/"}},
        {"operation_id": PROCESS, "parameters": {"at": "19-bm", "input": "runs/b/"}},
        {"operation_id": MOVE, "parameters": moved},
    ]
    thinking, _ = _argo(_said("propose", runs=runs))

    said = thinking.conclude(_pursued(_plan(processed=UNUSABLE)))

    assert isinstance(said, Propose)
    assert [run.operation_id for run in said.runs] == [COLLECT, PROCESS, MOVE]
    assert said.runs[2].parameters == moved


def test_a_plan_may_name_an_operation_only_an_earlier_round_ran() -> None:
    retry = (_step(0, PROCESS, {"at": "alcf", "input": "runs/a/"}, UNUSABLE),)
    before = _case(_plan(processed=UNAVAILABLE), execution_id="exec-0")
    runs = [{"operation_id": COLLECT, "parameters": {"at": "19-bm", "output": "runs/b/"}}]
    thinking, _ = _argo(_said("propose", runs=runs))

    said = thinking.conclude(_pursued(retry, before))

    assert isinstance(said, Propose)
    assert said.runs[0].operation_id == COLLECT


def test_a_plan_naming_an_operation_nothing_here_ran_is_not_an_answer() -> None:
    runs = [{"operation_id": "op-invented", "parameters": {"at": "19-bm"}}]
    thinking, _ = _argo(_said("propose", runs=runs))

    with pytest.raises(NotAnAnswerError):
        thinking.conclude(_pursued(_plan(processed=UNAVAILABLE)))


@pytest.mark.parametrize(
    "runs",
    [[], [{"operation_id": PROCESS}], [{"operation_id": PROCESS, "parameters": {}}], ["x"]],
)
def test_a_plan_with_an_empty_or_unparametered_run_is_not_an_answer(runs: list[Any]) -> None:
    thinking, _ = _argo(_said("propose", runs=runs))

    with pytest.raises(NotAnAnswerError):
        thinking.conclude(_pursued(_plan(processed=UNAVAILABLE)))


def test_the_schema_shown_first_is_the_broken_steps_and_every_other_is_shown_too() -> None:
    record = CannedRecord()
    thinking, gateway = _argo(_said("abstain"), record)

    thinking.conclude(_pursued(_plan(collected=UNAVAILABLE)))

    prompt = _prompt(gateway)
    assert prompt["operation_schema"] == {"title": COLLECT}
    assert sorted(prompt["other_operation_schemas"]) == [MOVE, PROCESS]
    assert record.schemas_asked[0] == COLLECT


def test_a_named_kind_with_no_pursuit_behind_it_is_referred_without_asking() -> None:
    thinking, gateway = _argo(_said("propose", parameters=ELSEWHERE))

    said = thinking.conclude(_case(_plan(processed=UNAVAILABLE)))

    assert isinstance(said, Refer)
    assert gateway.sent == []


def test_tries_are_counted_per_kind() -> None:
    thinking, gateway = _argo(_said("abstain"))
    first = _case(_plan(processed=UNAVAILABLE), execution_id="exec-0")
    second = _case(_plan(processed=UNAVAILABLE), execution_id="exec-1")

    thinking.conclude(_pursued(_plan(processed=UNUSABLE), first, second))

    assert len(gateway.sent) == 1
