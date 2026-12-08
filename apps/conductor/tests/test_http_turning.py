"""The adapter that turns pursuits, driven through a transport that answers like the keeper.

No server here, for the reason the tasking adapter's checks give: what this
adapter does is build requests and read answers. The one rule of the
keeper's written out below is the ceiling on a listing's page, because a
request over it is refused outright rather than served short, and a turner
asking for more than the ceiling would be refused on every pass.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

import pytest

from conductor.adapters.http_turning import HttpTurning
from conductor.turning import Round

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

BASE_URL = "https://keeper.example"
TOKEN = "a-turners-token"

PURSUIT_ID = "5b0e8f3a-2c41-4d7e-9a16-3f8b2c7d1e04"
OBSERVED_EXECUTION_ID = "0c1d2e3f-4a5b-4c6d-8e7f-9a0b1c2d3e4f"
DISPATCHED_EXECUTION_ID = "9f8e7d6c-5b4a-4392-8a1b-0c9d8e7f6a5b"
INQUIRY_ID = "3e2d1c0b-9a8f-4e7d-b6c5-a4b3c2d1e0f9"

KEEPER_PAGE_CEILING: Final = 100
"""The most rows the keeper's pursuit and execution listings serve.

Copied rather than imported, because the two packages share no code. The
keeper declares this bound on each listing's limit and answers a larger
limit with a 422 naming it, so a client asking for more gets nothing.
"""


@dataclass(slots=True)
class Reply:
    """One answer, in the shape the adapter reads an answer in."""

    status_code: int
    body: Any = None
    text: str = ""

    def json(self) -> Any:
        return self.body


@dataclass(slots=True)
class ReadingKeeper:
    """Answers the pursuit listing, a pursuit's detail and one execution the way the keeper does.

    A limit over the ceiling is refused with a 422 before anything is looked
    up, as the keeper refuses it. Any other route raises, so a check whose
    subject reached somewhere it was not meant to fails rather than passing
    on a default. The execution listing is one of those routes: nothing
    this adapter does needs it.
    """

    pursuits: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    details: dict[str, dict[str, Any]] = field(default_factory=dict[str, dict[str, Any]])
    statuses: dict[str, str] = field(default_factory=dict[str, str])
    limits: list[str] = field(default_factory=list[str])
    paths: list[str] = field(default_factory=list[str])

    def get(
        self,
        url: str,
        *,
        params: Mapping[str, str | Sequence[str]] | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> Reply:
        path = url.removeprefix(BASE_URL)
        self.paths.append(path)
        limit = (params or {}).get("limit")
        if isinstance(limit, str):
            self.limits.append(limit)
            if int(limit) > KEEPER_PAGE_CEILING:
                return Reply(422, text=f"limit: less than or equal to {KEEPER_PAGE_CEILING}")
        if path == "/pursuits":
            return Reply(200, {"items": self.pursuits, "next_cursor": None})
        execution_id = path.removeprefix("/executions/")
        if execution_id in self.statuses:
            return Reply(200, {"execution_id": execution_id, "status": self.statuses[execution_id]})
        pursuit_id = path.removeprefix("/pursuits/")
        if pursuit_id in self.details:
            return Reply(200, self.details[pursuit_id])
        raise AssertionError(f"nothing told this transport how to answer GET {path}")

    def post(
        self,
        url: str,
        *,
        json: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Reply:
        raise AssertionError(f"a read posted to {url}")


def test_listing_running_pursuits_asks_for_the_largest_page_the_keeper_serves() -> None:
    keeper = ReadingKeeper(
        pursuits=[{"pursuit_id": PURSUIT_ID}],
        details={PURSUIT_ID: {"beamline": "19-bm", "rounds": []}},
    )
    turning = HttpTurning(http=keeper, base_url=BASE_URL, token=TOKEN)

    running = turning.pursuits()

    assert [pursuit.pursuit_id for pursuit in running] == [PURSUIT_ID]
    assert keeper.limits == [str(KEEPER_PAGE_CEILING)], (
        "one page and no cursor, so the page asked for is the most the keeper will serve"
    )


def test_a_rounds_dispatch_is_read_off_the_pursuit_and_absent_where_it_dispatched_nothing() -> None:
    keeper = ReadingKeeper(
        pursuits=[{"pursuit_id": PURSUIT_ID}],
        details={
            PURSUIT_ID: {
                "beamline": "19-bm",
                "rounds": [
                    {
                        "index": 0,
                        "execution_id": OBSERVED_EXECUTION_ID,
                        "inquiry_id": INQUIRY_ID,
                        "outcome": "Advanced",
                        "proposal_id": "7a6b5c4d-3e2f-4a1b-9c8d-7e6f5a4b3c2d",
                        "dispatched_id": DISPATCHED_EXECUTION_ID,
                    },
                    {
                        "index": 1,
                        "execution_id": DISPATCHED_EXECUTION_ID,
                        "inquiry_id": "1f2e3d4c-5b6a-4978-8a9b-0c1d2e3f4a5b",
                        "outcome": None,
                        "proposal_id": None,
                        "dispatched_id": None,
                    },
                ],
            }
        },
    )
    turning = HttpTurning(http=keeper, base_url=BASE_URL, token=TOKEN)

    (pursuit,) = turning.pursuits()

    assert pursuit.rounds == (
        Round(
            index=0,
            execution_id=OBSERVED_EXECUTION_ID,
            inquiry_id=INQUIRY_ID,
            outcome="Advanced",
            dispatched_id=DISPATCHED_EXECUTION_ID,
        ),
        Round(
            index=1,
            execution_id=DISPATCHED_EXECUTION_ID,
            inquiry_id="1f2e3d4c-5b6a-4978-8a9b-0c1d2e3f4a5b",
        ),
    )


def test_the_dimension_a_pursuit_ran_out_of_is_read_off_its_detail() -> None:
    keeper = ReadingKeeper(
        pursuits=[{"pursuit_id": PURSUIT_ID}],
        details={PURSUIT_ID: {"beamline": "19-bm", "rounds": [], "exhausted_by": "Tokens"}},
    )
    turning = HttpTurning(http=keeper, base_url=BASE_URL, token=TOKEN)

    (pursuit,) = turning.pursuits()

    assert pursuit.exhausted_by == "Tokens"


@pytest.mark.parametrize(
    "detail",
    [
        {"beamline": "19-bm", "rounds": [], "exhausted_by": None},
        {"beamline": "19-bm", "rounds": []},
    ],
    ids=["named-none", "too-old-to-say"],
)
def test_a_pursuit_whose_detail_names_no_spent_dimension_reads_as_having_room(
    detail: dict[str, Any],
) -> None:
    keeper = ReadingKeeper(pursuits=[{"pursuit_id": PURSUIT_ID}], details={PURSUIT_ID: detail})
    turning = HttpTurning(http=keeper, base_url=BASE_URL, token=TOKEN)

    (pursuit,) = turning.pursuits()

    assert pursuit.exhausted_by is None


@pytest.mark.parametrize(
    ("status", "ended"),
    [
        ("Ended", True),
        ("Dispatched", False),
        ("Claimed", False),
        ("Running", False),
        ("Parked", False),
        ("Ready", False),
    ],
)
def test_an_execution_counts_as_ended_only_when_the_keeper_says_ended(
    status: str, ended: bool
) -> None:
    keeper = ReadingKeeper(statuses={DISPATCHED_EXECUTION_ID: status})
    turning = HttpTurning(http=keeper, base_url=BASE_URL, token=TOKEN)

    assert turning.ended(DISPATCHED_EXECUTION_ID) is ended


def test_whether_an_execution_ended_is_read_from_that_execution_and_no_listing() -> None:
    keeper = ReadingKeeper(statuses={DISPATCHED_EXECUTION_ID: "Ended"})
    turning = HttpTurning(http=keeper, base_url=BASE_URL, token=TOKEN)

    turning.ended(DISPATCHED_EXECUTION_ID)

    assert keeper.paths == [f"/executions/{DISPATCHED_EXECUTION_ID}"]
    assert keeper.limits == []
