"""The keeper seam reading the pursuit behind a question, over HTTP."""

from __future__ import annotations

from typing import Any

import pytest

from tests._fakes import CannedHttp, CannedResponse
from thinker.adapters.http_keeper import HttpKeeper, UnnarrowedPursuitError
from thinker.pursuit import Round

BASE = "https://keeper.example"

ASKED = "inq-2"

FOUND: dict[str, Any] = {"items": [{"pursuit_id": "pur-1"}], "next_cursor": None}

PURSUIT: dict[str, Any] = {
    "pursuit_id": "pur-1",
    "actor_id": "act-1",
    "goal": "reconstruct the sample",
    "beamline": "19-bm",
    "scopes": ["19bm:TomoScan:"],
    "places": ["19-bm", "alcf"],
    "compute_places": ["alcf", "19-bm"],
    "budget": {"Rounds": 8, "Tokens": 1000},
    "spent": {"Rounds": 2, "Tokens": 40, "WallSeconds": 600},
    "started_at": "2026-12-08T09:00:00+00:00",
    "status": "Running",
    "stopped_by": None,
    "held_for": None,
    "held_because": None,
    "rounds": [
        {
            "index": 0,
            "execution_id": "exec-0",
            "inquiry_id": "inq-1",
            "outcome": "Advanced",
            "proposal_id": "prop-1",
            "dispatched_id": "exec-1",
        },
        {
            "index": 1,
            "execution_id": "exec-1",
            "inquiry_id": ASKED,
            "outcome": None,
            "proposal_id": None,
            "dispatched_id": None,
        },
    ],
}


def _keeper(**gets: CannedResponse) -> tuple[HttpKeeper, CannedHttp]:
    http = CannedHttp(gets=gets)
    return HttpKeeper(http=http, base_url=BASE, token="a-token"), http


def _found(**gets: CannedResponse) -> tuple[HttpKeeper, CannedHttp]:
    return _keeper(
        **{f"/pursuits?inquiry_id={ASKED}&limit=1": CannedResponse(200, FOUND)},
        **{"/pursuits/pur-1": CannedResponse(200, PURSUIT)},
        **gets,
    )


def test_the_pursuit_is_found_by_the_question_and_asked_for_one_row() -> None:
    keeper, http = _found()

    keeper.pursuit(ASKED)

    path, params, _timeout = http.asked_with[0]
    assert (path, params) == ("/pursuits", {"inquiry_id": ASKED, "limit": "1"})
    assert http.requested[1] == ("GET", "/pursuits/pur-1")


def test_a_question_no_pursuit_put_reads_as_none_after_one_request() -> None:
    empty = CannedResponse(200, {"items": [], "next_cursor": None})
    keeper, http = _keeper(**{f"/pursuits?inquiry_id={ASKED}&limit=1": empty})

    assert keeper.pursuit(ASKED) is None
    assert len(http.requested) == 1


def test_the_pursuit_carries_its_grants_and_spending_as_the_record_spells_them() -> None:
    keeper, _http = _found()

    pursuit = keeper.pursuit(ASKED)

    assert pursuit is not None
    assert (pursuit.pursuit_id, pursuit.goal, pursuit.beamline, pursuit.status) == (
        "pur-1",
        "reconstruct the sample",
        "19-bm",
        "Running",
    )
    assert pursuit.scopes == ("19bm:TomoScan:",)
    assert pursuit.places == ("19-bm", "alcf")
    assert pursuit.compute_places == ("alcf", "19-bm")
    assert pursuit.budget == {"Rounds": 8, "Tokens": 1000}
    assert pursuit.spent == {"Rounds": 2, "Tokens": 40, "WallSeconds": 600}


def test_the_rounds_come_back_in_order_and_without_their_cases() -> None:
    keeper, _http = _found()

    pursuit = keeper.pursuit(ASKED)

    assert pursuit is not None
    assert pursuit.rounds == (
        Round(
            index=0,
            execution_id="exec-0",
            inquiry_id="inq-1",
            outcome="Advanced",
            dispatched_id="exec-1",
        ),
        Round(index=1, execution_id="exec-1", inquiry_id=ASKED, outcome=None, dispatched_id=None),
    )


def test_a_keeper_that_ignored_the_filter_is_refused_rather_than_believed() -> None:
    someone_elses = {**PURSUIT, "rounds": PURSUIT["rounds"][:1]}
    keeper, _http = _keeper(
        **{f"/pursuits?inquiry_id={ASKED}&limit=1": CannedResponse(200, FOUND)},
        **{"/pursuits/pur-1": CannedResponse(200, someone_elses)},
    )

    with pytest.raises(UnnarrowedPursuitError, match=ASKED):
        keeper.pursuit(ASKED)
