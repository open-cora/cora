"""The keeper seam over HTTP: what it asks for, and what it makes of the answers."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, get_args

import pytest

from tests._fakes import CannedHttp, CannedResponse
from thinker.adapters.http_keeper import (
    CONCLUSIONS,
    HttpKeeper,
    RequestRefusedError,
    UnknownConclusionError,
)
from thinker.case import Address, Boundary, Dataset, Outcome, Question
from thinker.conclusions import Abstain, Conclusion, Propose, Refer, Run, Stop
from thinker.seams import Gathering

if TYPE_CHECKING:
    from collections.abc import Mapping

BASE = "https://keeper.example"

PROCEDURE: dict[str, Any] = {
    "procedure_id": "proc-1",
    "name": "an edge scan",
    "beamline": "2-BM",
    "steps": [
        {"kind": "move", "step_id": "s1", "record": "motor:x", "to": 1.5},
        {
            "kind": "run",
            "step_id": "s2",
            "operation_id": "op-9",
            "parameters": {"exposure": 2},
            "scopes": ["motor:x"],
        },
    ],
}

EXECUTION: dict[str, Any] = {
    "execution_id": "exec-1",
    "procedure_id": "proc-1",
    "procedure_name": "an edge scan",
    "beamline": "2-BM",
    "status": "Ended",
    "steps": [
        {
            "step_id": "es1",
            "describes": "move motor:x to 1.5",
            "procedure_step_id": "s1",
            "outcome": "Done",
            "engine_reference": None,
            "engine_state": None,
            "cause": None,
            "setup": None,
        },
        {
            "step_id": "es2",
            "describes": "run op-9",
            "procedure_step_id": "s2",
            "outcome": None,
            "engine_reference": None,
            "engine_state": None,
            "cause": None,
            "setup": None,
        },
    ],
}


COLLECTED: dict[str, Any] = {
    **PROCEDURE,
    "steps": [
        PROCEDURE["steps"][0],
        {
            "kind": "run",
            "step_id": "s2",
            "operation_id": "op-collect",
            "parameters": {"config": "smoke", "override": {"NumAngles": 32}},
            "scopes": ["motor:x"],
        },
    ],
}
"""The procedure above with its run naming a setup, and overriding one of its settings."""

PINNED: dict[str, Any] = {
    **EXECUTION,
    "steps": [
        EXECUTION["steps"][0],
        {
            **EXECUTION["steps"][1],
            "outcome": "Done",
            "setup": {"setup_id": "setup-1", "revision": 3},
        },
    ],
}
"""An execution of it, whose run dispatch pinned to the third revision of that setup."""

SETUP: dict[str, Any] = {
    "setup_id": "setup-1",
    "beamline": "2-BM",
    "operation_id": "op-collect",
    "name": "smoke",
    "revision": 3,
    "settings": {"NumAngles": 16, "ExposureTime": 0.05},
    "settings_schema": {"type": "object"},
}


NOTHING_FILED: dict[str, Any] = {"items": [], "next_cursor": None}
"""A dataset listing with nothing in it, which is what custody holds for most steps."""


def _filed(*datasets: dict[str, Any], next_cursor: str | None = None) -> CannedResponse:
    """One page of a dataset listing, holding the datasets given."""
    return CannedResponse(200, {"items": list(datasets), "next_cursor": next_cursor})


def _a_dataset(dataset_id: str, *refs: tuple[str, str]) -> dict[str, Any]:
    """A dataset as the listing shows it, filed against the walked run step."""
    return {
        "dataset_id": dataset_id,
        "execution_id": "exec-1",
        "step_id": "es2",
        "external_refs": [{"scheme": scheme, "value": value} for scheme, value in refs],
        "created_at": "2026-01-01T00:00:00Z",
    }


def _keeper(
    *,
    execution: dict[str, Any] | None = None,
    procedure: dict[str, Any] | None = None,
    posts: dict[str, CannedResponse] | None = None,
    setups: dict[str, CannedResponse] | None = None,
    filed: dict[str, CannedResponse] | None = None,
) -> tuple[HttpKeeper, CannedHttp]:
    """The adapter over one execution and its procedure.

    Every step's dataset listing answers empty unless `filed` says
    otherwise, keyed by path and query the way the fake keys them.
    """
    http = CannedHttp(
        gets={
            "/executions/exec-1": CannedResponse(200, execution if execution else EXECUTION),
            "/procedures/proc-1": CannedResponse(200, procedure if procedure else PROCEDURE),
            "/datasets": CannedResponse(200, NOTHING_FILED),
            **(setups or {}),
            **(filed or {}),
        },
        posts=posts or {"/plans": CannedResponse(201, {"proposal_id": "proposal-1"})},
    )
    return HttpKeeper(http=http, base_url=BASE, token="a-token"), http


def _taking(page: dict[str, Any]) -> tuple[HttpKeeper, CannedHttp]:
    http = CannedHttp(gets={"/inquiries": CannedResponse(200, page)})
    return HttpKeeper(http=http, base_url=BASE, token="a-token"), http


AN_OPEN_QUESTION: dict[str, Any] = {
    "items": [
        {
            "inquiry_id": "inquiry-9",
            "execution_id": "exec-1",
            "objective": "is one scan enough",
        }
    ],
    "next_cursor": None,
}


def test_take_asks_only_for_questions_nobody_has_taken_up() -> None:
    """One row, open, and the wait it was given.

    Asking for a page would mean holding rows a second thinker may claim
    while the first is still thinking about the head of them.
    """
    keeper, http = _taking(AN_OPEN_QUESTION)

    keeper.take(30.0)

    path, params, _timeout = http.asked_with[0]
    assert path == "/inquiries"
    assert params == {"status": "Open", "limit": "1", "wait": "30.0"}


def test_take_gives_the_socket_longer_than_the_wait_it_asks_for() -> None:
    """The failure this margin exists to prevent, and the reason it is
    asserted rather than trusted.

    A timeout equal to the wait races the keeper, which answers at its
    ceiling. Every quiet ask would raise instead of coming back empty,
    and the symptom is not a crash: it is a thinker that is running,
    pointed at the right route, and picking nothing up.
    """
    keeper, http = _taking({"items": [], "next_cursor": None})

    keeper.take(30.0)

    _path, _params, timeout = http.asked_with[0]
    assert timeout is not None
    assert timeout > 30.0


def test_take_builds_the_whole_question_from_the_one_row() -> None:
    """No second request, because the listing carries all three facts.

    Reading the inquiry back through `read_inquiry` would ask the keeper for
    what it has just said, and would be a second place the same three
    fields are taken off a record that holds more.
    """
    keeper, http = _taking(AN_OPEN_QUESTION)

    question = keeper.take(30.0)

    assert question == Question(
        inquiry_id="inquiry-9",
        execution_id="exec-1",
        objective="is one scan enough",
    )
    assert http.requested == [("GET", "/inquiries")]


def test_take_answers_nothing_when_the_wait_ran_out_empty() -> None:
    """The ordinary case at a quiet facility, and not a failure."""
    keeper, _http = _taking({"items": [], "next_cursor": None})

    assert keeper.take(30.0) is None


def _reported(became: Mapping[str, Outcome | None]) -> dict[str, str | None]:
    """Only the driver's word per step, for the checks that are about keying.

    Those checks are about which step an outcome lands on and not about
    what it says, so they compare the one word they are about rather than
    growing two more columns every time the record learns a field.
    """
    return {step_id: None if o is None else o.reported for step_id, o in became.items()}


def test_read_asks_for_the_execution_and_then_the_procedure_it_cites() -> None:
    """Two requests first, because the keeper keeps the two halves apart."""
    keeper, http = _keeper()
    keeper.read("exec-1")
    assert http.requested[:2] == [("GET", "/executions/exec-1"), ("GET", "/procedures/proc-1")]


def test_read_keys_each_outcome_by_the_composed_step_it_cites() -> None:
    """The whole adapter contract, in one assertion.

    A walked step carries two ids: its own, and the composed step it was
    dispatched from. Only the second is what the intent is keyed by, and
    keying by the first would hand the core two halves that share no key
    and look like two executions.
    """
    keeper, _ = _keeper()
    reading = keeper.read("exec-1")
    assert _reported(reading.became) == {"s1": "Done", "s2": None}
    assert [step_id for step_id, _ in reading.asked] == ["s1", "s2"]


def test_read_keys_the_record_the_same_way_whatever_order_it_arrives_in() -> None:
    """Nothing here depends on the two lists lining up, which is the point."""
    reversed_record = {**EXECUTION, "steps": list(reversed(EXECUTION["steps"]))}
    keeper, _ = _keeper(execution=reversed_record)
    assert _reported(keeper.read("exec-1").became) == {"s1": "Done", "s2": None}


def test_read_carries_the_procedures_own_description_of_a_step() -> None:
    """Not interpreted into a shape of this package's own, so nothing is dropped."""
    keeper, _ = _keeper()
    assert keeper.read("exec-1").asked[1][1] == PROCEDURE["steps"][1]


def test_read_keeps_a_skipped_step_distinct_from_a_step_that_reported_nothing() -> None:
    """The keeper draws that line, so flattening it here would erase it."""
    skipped = {
        **EXECUTION,
        "steps": [{**EXECUTION["steps"][0]}, {**EXECUTION["steps"][1], "outcome": "Skipped"}],
    }
    keeper, _ = _keeper(execution=skipped)
    assert _reported(keeper.read("exec-1").became) == {"s1": "Done", "s2": "Skipped"}


def test_read_carries_the_engine_state_beside_the_word_the_driver_reported() -> None:
    """The two claims the keeper refuses to reconcile both reach the case.

    A run step whose seam returned and whose engine then failed is the
    case this is here for. The driver saw a clean dispatch and says so,
    the engine says the run broke, and an adapter that kept the first
    word alone would hand the core a failure wearing the word for
    success.
    """
    failed_in_the_engine = {
        **EXECUTION,
        "steps": [
            {**EXECUTION["steps"][0]},
            {
                **EXECUTION["steps"][1],
                "outcome": "Done",
                "engine_reference": "run-77",
                "engine_state": "Failed",
            },
        ],
    }
    keeper, _ = _keeper(execution=failed_in_the_engine)

    assert keeper.read("exec-1").became["s2"] == Outcome(
        reported="Done", engine_state="Failed", cause=None
    )


def test_read_carries_the_cause_of_a_step_whose_seam_raised() -> None:
    """An exception's class name is the most the record holds, and it travels.

    Not its message, which the keeper refuses to store. What reaches a
    case is therefore what kind of thing went wrong and never why, which
    is the honest ceiling rather than something this adapter drops.
    """
    broke = {
        **EXECUTION,
        "steps": [
            {**EXECUTION["steps"][0], "outcome": "Broken", "cause": "TimeoutError"},
            {**EXECUTION["steps"][1]},
        ],
    }
    keeper, _ = _keeper(execution=broke)

    assert keeper.read("exec-1").became["s1"] == Outcome(
        reported="Broken", engine_state=None, cause="TimeoutError"
    )


def test_read_leaves_the_engine_words_empty_for_a_step_that_opened_no_run() -> None:
    """A set has no engine to hear from, and that is not a missing reading."""
    keeper, _ = _keeper()

    assert keeper.read("exec-1").became["s1"] == Outcome(
        reported="Done", engine_state=None, cause=None
    )


def test_read_reports_nothing_for_a_step_with_no_outcome_whatever_else_it_carries() -> None:
    """The outcome alone decides whether the record said anything about a step.

    A step the walk never reached can still carry an engine reference
    from a run somebody opened against it, and building an outcome out of
    the leftovers would make a step nobody reported on look reported.
    """
    stray = {
        **EXECUTION,
        "steps": [
            {**EXECUTION["steps"][0]},
            {**EXECUTION["steps"][1], "outcome": None, "engine_reference": "run-88"},
        ],
    }
    keeper, _ = _keeper(execution=stray)

    assert keeper.read("exec-1").became["s2"] is None


def test_read_takes_ended_off_the_status_rather_than_off_the_outcomes() -> None:
    keeper, _ = _keeper()
    assert keeper.read("exec-1").ended

    running = {**EXECUTION, "status": "Running"}
    keeper, _ = _keeper(execution=running)
    assert not keeper.read("exec-1").ended


def test_read_names_the_procedure_by_the_name_the_procedure_gives() -> None:
    """The execution carries a name too, and the two could drift apart."""
    keeper, _ = _keeper()
    assert keeper.read("exec-1").procedure == "an edge scan"


def test_read_sends_the_token_on_every_request() -> None:
    keeper, http = _keeper()
    keeper.read("exec-1")
    assert http.headers_seen == [{"Authorization": "Bearer a-token"}] * 4


def test_read_refuses_an_execution_the_keeper_does_not_hold() -> None:
    keeper = HttpKeeper(http=CannedHttp(), base_url=BASE, token="a-token")
    with pytest.raises(RequestRefusedError) as refused:
        keeper.read("exec-1")
    assert refused.value.status == 404
    assert refused.value.path == "/executions/exec-1"


def test_read_does_not_ask_for_a_procedure_when_the_execution_was_refused() -> None:
    http = CannedHttp()
    with pytest.raises(RequestRefusedError):
        HttpKeeper(http=http, base_url=BASE, token="a-token").read("exec-1")
    assert http.requested == [("GET", "/executions/exec-1")]


def _collecting(*, setup_answers: bool = True) -> tuple[HttpKeeper, CannedHttp]:
    """The adapter over an execution whose run was pinned to a setup.

    With `setup_answers` false the setup's route is left unmapped, which
    answers 404 the way the keeper does for a revision it does not hold.
    """
    return _keeper(
        execution=PINNED,
        procedure=COLLECTED,
        setups={"/setups/setup-1": CannedResponse(200, SETUP)} if setup_answers else None,
    )


def test_read_asks_for_a_pinned_setup_at_the_revision_the_execution_pinned() -> None:
    """A setup revised since dispatch is not what the run was given."""
    keeper, http = _collecting()

    keeper.read("exec-1")

    assert [
        (path, params) for path, params, _ in http.asked_with if path.startswith("/setups")
    ] == [("/setups/setup-1", {"revision": "3"})]


def test_read_keys_pinned_settings_by_the_composed_step_the_pin_sits_on() -> None:
    """The same key an outcome is keyed by, and not the walked step's own id."""
    keeper, _ = _collecting()

    assert list(keeper.read("exec-1").pinned) == ["s2"]


def test_read_hands_back_pinned_settings_with_no_override_written_over_them() -> None:
    """The override is on the procedure's step and the pin on the execution's.

    Writing one over the other here would be this adapter pairing the two
    halves, which is the one thing it is built not to do.
    """
    keeper, _ = _collecting()

    assert keeper.read("exec-1").pinned["s2"] == {"NumAngles": 16, "ExposureTime": 0.05}


def test_read_lets_a_pinned_setup_it_could_not_read_through() -> None:
    """A step left without the settings it was pinned to reads as pinned to none."""
    keeper, _ = _collecting(setup_answers=False)

    with pytest.raises(RequestRefusedError) as refused:
        keeper.read("exec-1")
    assert refused.value.path == "/setups/setup-1"


def test_read_keys_what_each_step_produced_by_the_composed_step_it_cites() -> None:
    """Custody files a dataset under the walked id, and the case keys by the composed one.

    Asking custody by the composed id would find nothing, and the run step
    would read as one that produced nothing.
    """
    keeper, _ = _keeper(
        filed={
            "/datasets?step_id=es2": _filed(
                _a_dataset("ds-1", ("place", "alcf:runs/exec-1/"), ("file", "/data/scan.h5"))
            )
        }
    )

    assert keeper.read("exec-1").produced == {
        "s1": (),
        "s2": (
            Dataset(
                dataset_id="ds-1",
                addresses=(
                    Address(scheme="place", value="alcf:runs/exec-1/"),
                    Address(scheme="file", value="/data/scan.h5"),
                ),
            ),
        ),
    }


def test_read_asks_what_a_step_produced_even_before_it_reported_an_outcome() -> None:
    """A detector files its output while the step driving it is still running."""
    keeper, http = _keeper()

    keeper.read("exec-1")

    assert [params for path, params, _ in http.asked_with if path == "/datasets"] == [
        {"step_id": "es1"},
        {"step_id": "es2"},
    ]


def test_read_follows_a_steps_dataset_listing_to_its_last_page() -> None:
    """The first page alone would drop whatever custody filed after it."""
    keeper, _ = _keeper(
        filed={
            "/datasets?step_id=es2": _filed(_a_dataset("ds-1"), next_cursor="page-2"),
            "/datasets?cursor=page-2&step_id=es2": _filed(_a_dataset("ds-2")),
        }
    )

    produced = keeper.read("exec-1").produced["s2"]

    assert [dataset.dataset_id for dataset in produced] == ["ds-1", "ds-2"]


def test_read_lets_a_dataset_listing_it_could_not_read_through() -> None:
    """A refused listing is not a step that produced nothing."""
    keeper, _ = _keeper(filed={"/datasets": CannedResponse(500, text="custody is down")})

    with pytest.raises(RequestRefusedError) as refused:
        keeper.read("exec-1")
    assert refused.value.path == "/datasets"


def test_propose_sends_every_run_in_the_order_it_was_given() -> None:
    keeper, http = _keeper()

    keeper.propose((Run("op-collect", {"output": "runs/x/"}), Run("op-move", {"path": "runs/x/"})))

    assert http.sent == [
        (
            "/plans",
            {
                "runs": [
                    {"operation_id": "op-collect", "parameters": {"output": "runs/x/"}},
                    {"operation_id": "op-move", "parameters": {"path": "runs/x/"}},
                ]
            },
        )
    ]


def test_propose_sends_one_run_as_a_plan_of_one() -> None:
    """One route for every length, so the record holds one kind of proposal."""
    keeper, http = _keeper()

    keeper.propose((Run("op-9", {"exposure": 2}),))

    assert http.sent == [
        ("/plans", {"runs": [{"operation_id": "op-9", "parameters": {"exposure": 2}}]})
    ]


def test_propose_returns_the_id_the_keeper_gave_the_proposal() -> None:
    keeper, _ = _keeper(posts={"/plans": CannedResponse(201, {"proposal_id": "proposal-42"})})
    assert keeper.propose((Run("op-9", {}),)) == "proposal-42"


def test_propose_lets_a_refusal_of_the_operations_schema_through() -> None:
    """A proposal that could not have run is worth more as an error than a row."""
    keeper, _ = _keeper(
        posts={"/plans": CannedResponse(400, text="Run 0 cannot run with these values")}
    )
    with pytest.raises(RequestRefusedError) as refused:
        keeper.propose((Run("op-9", {"exposure": "two"}),))
    assert refused.value.status == 400
    assert "Run 0 cannot run with these values" in str(refused.value)


def test_propose_lets_a_retired_operation_through_as_a_refusal() -> None:
    """The status a claim reads as somebody else's question is a fault here."""
    keeper, _ = _keeper(posts={"/plans": CannedResponse(409, text="operation retired")})
    with pytest.raises(RequestRefusedError) as refused:
        keeper.propose((Run("op-9", {}),))
    assert refused.value.status == 409


def test_propose_refuses_an_answer_that_is_not_the_created_status() -> None:
    """200 on a route that creates something means the keeper is not the keeper."""
    keeper, _ = _keeper(posts={"/plans": CannedResponse(200, {"proposal_id": "p"})})
    with pytest.raises(RequestRefusedError):
        keeper.propose((Run("op-9", {}),))


def test_a_refusal_names_the_method_and_path_that_drew_it() -> None:
    keeper, _ = _keeper(posts={"/plans": CannedResponse(403, text="not granted")})
    with pytest.raises(RequestRefusedError) as refused:
        keeper.propose((Run("op-9", {}),))
    assert refused.value.method == "POST"
    assert refused.value.path == "/plans"
    assert "POST /plans: 403" in str(refused.value)


INQUIRY: dict[str, Any] = {
    "inquiry_id": "inquiry-1",
    "actor_id": "actor-1",
    "execution_id": "exec-1",
    "objective": "find the absorption edge",
    "execution_step_count": 2,
    "status": "Open",
    "conclusion": None,
    "observed_step_count": None,
    "execution_ended": None,
    "proposal_id": None,
}


def _inquiry_keeper(
    *,
    inquiry: dict[str, Any] | None = None,
    posts: dict[str, CannedResponse] | None = None,
) -> tuple[HttpKeeper, CannedHttp]:
    http = CannedHttp(
        gets={"/inquiries/inquiry-1": CannedResponse(200, inquiry if inquiry else INQUIRY)},
        posts=posts
        or {
            "/inquiries": CannedResponse(201, {"inquiry_id": "inquiry-1"}),
            "/inquiries/inquiry-1/claim": CannedResponse(204),
            "/inquiries/inquiry-1/answer": CannedResponse(204),
        },
    )
    return HttpKeeper(http=http, base_url=BASE, token="a-token"), http


def test_ask_posts_the_execution_and_the_objective_and_no_time() -> None:
    """The keeper is the authority for when a question was put, because
    the call is the putting."""
    keeper, http = _inquiry_keeper()

    keeper.ask("exec-1", "find the edge")

    assert http.sent == [("/inquiries", {"execution_id": "exec-1", "objective": "find the edge"})]


def test_ask_returns_the_question_with_the_id_the_keeper_minted() -> None:
    """A whole question comes back, so a thinker that opened one holds
    what a thinker handed one holds."""
    keeper, _http = _inquiry_keeper()

    question = keeper.ask("exec-1", "find the edge")

    assert (question.inquiry_id, question.execution_id, question.objective) == (
        "inquiry-1",
        "exec-1",
        "find the edge",
    )


def test_ask_lets_a_refused_objective_through() -> None:
    """A question the record will not hold is not one to think about and
    then discover has nowhere to land."""
    keeper, _http = _inquiry_keeper(
        posts={"/inquiries": CannedResponse(400, text="objective is empty after trimming")}
    )

    with pytest.raises(RequestRefusedError):
        keeper.ask("exec-1", "   ")


def test_read_back_carries_the_execution_and_objective_off_the_record() -> None:
    keeper, _http = _inquiry_keeper()

    question = keeper.read_inquiry("inquiry-1")

    assert (question.execution_id, question.objective) == (
        "exec-1",
        "find the absorption edge",
    )


def test_read_back_refuses_an_id_naming_no_inquiry() -> None:
    keeper, _http = _inquiry_keeper()

    with pytest.raises(RequestRefusedError):
        keeper.read_inquiry("inquiry-absent")


def test_claim_reports_that_the_question_was_this_thinkers_to_take() -> None:
    keeper, _http = _inquiry_keeper()

    assert keeper.claim("inquiry-1") is True


def test_claim_reports_a_question_another_thinker_holds_without_raising() -> None:
    """409 is an ordinary outcome rather than a fault, and travels as
    False so a caller does not treat a healthy race as an outage."""
    keeper, _http = _inquiry_keeper(
        posts={"/inquiries/inquiry-1/claim": CannedResponse(409, text="not open")}
    )

    assert keeper.claim("inquiry-1") is False


def test_claim_raises_on_an_id_naming_no_inquiry() -> None:
    """Not a refusal to claim. Reporting a 404 as "somebody else has it"
    would send a caller looking for a thinker that does not exist."""
    keeper, _http = _inquiry_keeper(
        posts={"/inquiries/inquiry-1/claim": CannedResponse(404, text="no such inquiry")}
    )

    with pytest.raises(RequestRefusedError):
        keeper.claim("inquiry-1")


@pytest.mark.parametrize(
    ("conclusion", "word"),
    [
        (Propose((Run("op-9", {"exposure": 2}),), said="again"), "Propose"),
        (Stop(said="met"), "Stop"),
        (Abstain(said="nothing"), "Abstain"),
        (Refer(said="look"), "Refer"),
    ],
    ids=lambda value: value if isinstance(value, str) else type(value).__name__,
)
def test_answer_sends_each_conclusion_as_the_word_the_record_spells_it(
    conclusion: Conclusion, word: str
) -> None:
    keeper, http = _inquiry_keeper()

    keeper.answer(
        "inquiry-1", conclusion, Boundary(observed_step_count=2, execution_ended=True), None
    )

    assert http.sent[0][1] is not None
    assert http.sent[0][1]["conclusion"] == word


def test_answer_sends_the_observation_boundary_with_the_conclusion() -> None:
    """A conclusion nobody can weigh is what recording the boundary was
    meant to prevent, so it travels on the same request."""
    keeper, http = _inquiry_keeper()

    keeper.answer(
        "inquiry-1",
        Stop(said="met"),
        Boundary(observed_step_count=1, execution_ended=False),
        None,
    )

    sent = http.sent[0][1]
    assert sent is not None
    assert (sent["observed_step_count"], sent["execution_ended"]) == (1, False)


def test_answer_names_the_proposal_on_the_arm_that_wrote_one() -> None:
    keeper, http = _inquiry_keeper()

    keeper.answer(
        "inquiry-1",
        Propose((Run("op-9", {}),), said="again"),
        Boundary(observed_step_count=2, execution_ended=True),
        "proposal-42",
    )

    sent = http.sent[0][1]
    assert sent is not None
    assert sent["proposal_id"] == "proposal-42"


def test_answer_sends_no_proposal_on_the_arms_that_wrote_none() -> None:
    keeper, http = _inquiry_keeper()

    keeper.answer(
        "inquiry-1",
        Abstain(said="nothing"),
        Boundary(observed_step_count=0, execution_ended=False),
        None,
    )

    sent = http.sent[0][1]
    assert sent is not None
    assert sent["proposal_id"] is None


def test_answer_sends_the_grounds_a_conclusion_names() -> None:
    keeper, http = _inquiry_keeper()

    keeper.answer(
        "inquiry-1",
        Abstain(said="nothing new", grounds="no-new-data"),
        Boundary(observed_step_count=0, execution_ended=False),
        None,
    )

    sent = http.sent[0][1]
    assert sent is not None
    assert sent["grounds"] == "no-new-data"


def test_answer_sends_no_grounds_key_when_the_conclusion_names_none() -> None:
    """Absent rather than null, so an answer without grounds is the request
    it was before the field existed."""
    keeper, http = _inquiry_keeper()

    keeper.answer(
        "inquiry-1",
        Refer(said="look at this"),
        Boundary(observed_step_count=0, execution_ended=False),
        None,
    )

    sent = http.sent[0][1]
    assert sent is not None
    assert "grounds" not in sent


def test_answer_lets_a_refused_answer_through() -> None:
    keeper, _http = _inquiry_keeper(
        posts={"/inquiries/inquiry-1/answer": CannedResponse(409, text="already answered")}
    )

    with pytest.raises(RequestRefusedError):
        keeper.answer(
            "inquiry-1",
            Stop(said="met"),
            Boundary(observed_step_count=2, execution_ended=True),
            None,
        )


def test_answer_refuses_a_conclusion_this_adapter_has_no_word_for() -> None:
    """A fifth conclusion has to be given a word deliberately. Falling back
    to the class name would send the record something it will refuse, or
    worse a word it happens to accept."""

    class Ponder(Stop):
        """A conclusion nothing has mapped."""

    keeper, _http = _inquiry_keeper()

    with pytest.raises(UnknownConclusionError):
        keeper.answer(
            "inquiry-1",
            Ponder(said="hmm"),
            Boundary(observed_step_count=2, execution_ended=True),
            None,
        )


def test_every_conclusion_class_has_a_word_in_this_adapter() -> None:
    """The check that keeps the mapping honest as the four change. It
    ranges over the union rather than a list written here, so a fifth
    conclusion fails this instead of failing at a beamline."""
    assert set(get_args(Conclusion)) == set(CONCLUSIONS)


def _gathering(**gets: CannedResponse) -> tuple[HttpKeeper, CannedHttp]:
    """The adapter, answering the lookups a profile makes before deciding."""
    http = CannedHttp(gets=dict(gets), posts={})
    return HttpKeeper(http=http, base_url=BASE, token="a-token"), http


def test_this_adapter_answers_the_gathering_seam_as_well_as_the_others() -> None:
    """One adapter for every door to the keeper, which is what the seams say.

    The gathering verbs used to live in a module beside the profiles that
    built its own client out of an environment variable, so the thinker
    reached the same record two ways with two credentials loaded from one
    file twice.
    """
    keeper, _ = _gathering()
    assert isinstance(keeper, Gathering)


def test_an_execution_is_handed_back_as_the_record_wrote_it() -> None:
    """Unparsed, because the walked step ids are the point and a case drops them."""
    keeper, _ = _gathering(**{"/executions/exec-1": CannedResponse(200, EXECUTION)})

    assert keeper.execution("exec-1") == EXECUTION


def test_an_operations_schema_comes_back_without_the_rest_of_the_operation() -> None:
    schema = {"required": ["NumAngles"], "properties": {"NumAngles": {"type": "integer"}}}
    keeper, _ = _gathering(
        **{"/operations/op-1": CannedResponse(200, {"name": "scan", "parameters_schema": schema})}
    )

    assert keeper.operation_schema("op-1") == schema


def test_an_operation_declaring_no_schema_answers_empty_rather_than_raising() -> None:
    """No bounds is an answer about the record; a failed request is not."""
    keeper, _ = _gathering(**{"/operations/op-1": CannedResponse(200, {"name": "scan"})})

    assert keeper.operation_schema("op-1") == {}


def test_a_step_that_produced_nothing_answers_empty_and_not_an_error() -> None:
    """A run that ended well and recorded nothing is the shape worth noticing."""
    keeper, _ = _gathering(**{"/datasets": CannedResponse(200, {"items": []})})

    assert keeper.datasets("step-1") == []


def test_a_refused_lookup_raises_rather_than_reading_as_an_empty_facility() -> None:
    """Empty context reads to a model as a beamline where nothing was tried."""
    keeper, _ = _gathering(**{"/datasets": CannedResponse(500, {})})

    with pytest.raises(RequestRefusedError):
        keeper.datasets("step-1")


def test_operations_asks_for_every_one_under_the_name_retired_ones_included() -> None:
    """A step walked before its operation was redefined cites the retired id."""
    keeper, http = _gathering(
        **{"/operations": CannedResponse(200, {"items": [], "next_cursor": None})}
    )

    keeper.operations("process")

    assert http.asked_with[0][1] == {"name": "process", "include_retired": "true"}


def test_operations_follows_the_listing_to_its_last_page() -> None:
    """A name is not unique in the record, so the one wanted may be on any page."""
    first = {"items": [{"operation_id": "op-new"}], "next_cursor": "page-2"}
    last = {"items": [{"operation_id": "op-old"}], "next_cursor": None}
    keeper, _ = _gathering(
        **{
            "/operations?include_retired=true&name=process": CannedResponse(200, first),
            "/operations?cursor=page-2&include_retired=true&name=process": CannedResponse(
                200, last
            ),
        }
    )

    assert [row["operation_id"] for row in keeper.operations("process")] == ["op-new", "op-old"]
