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

from conductor.adapters.http_turning import HttpTurning

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

BASE_URL = "https://keeper.example"
TOKEN = "a-turners-token"

PURSUIT_ID = "5b0e8f3a-2c41-4d7e-9a16-3f8b2c7d1e04"
OLDER_EXECUTION_ID = "0c1d2e3f-4a5b-4c6d-8e7f-9a0b1c2d3e4f"
NEWER_EXECUTION_ID = "9f8e7d6c-5b4a-4392-8a1b-0c9d8e7f6a5b"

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
class ListingKeeper:
    """Answers the two listings and a pursuit's detail the way the keeper does.

    A limit over the ceiling is refused with a 422 before anything is looked
    up, as the keeper refuses it. Any other route raises, so a check whose
    subject reached somewhere it was not meant to fails rather than passing
    on a default.
    """

    pursuits: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    details: dict[str, dict[str, Any]] = field(default_factory=dict[str, dict[str, Any]])
    executions: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    limits: list[str] = field(default_factory=list[str])

    def get(
        self,
        url: str,
        *,
        params: Mapping[str, str | Sequence[str]] | None = None,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> Reply:
        path = url.removeprefix(BASE_URL)
        limit = (params or {}).get("limit")
        if isinstance(limit, str):
            self.limits.append(limit)
            if int(limit) > KEEPER_PAGE_CEILING:
                return Reply(422, text=f"limit: less than or equal to {KEEPER_PAGE_CEILING}")
        if path == "/pursuits":
            return Reply(200, {"items": self.pursuits, "next_cursor": None})
        if path == "/executions":
            return Reply(200, {"items": self.executions, "next_cursor": None})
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
    keeper = ListingKeeper(
        pursuits=[{"pursuit_id": PURSUIT_ID}],
        details={PURSUIT_ID: {"beamline": "19-bm", "rounds": []}},
    )
    turning = HttpTurning(http=keeper, base_url=BASE_URL, token=TOKEN)

    running = turning.pursuits()

    assert [pursuit.pursuit_id for pursuit in running] == [PURSUIT_ID]
    assert keeper.limits == [str(KEEPER_PAGE_CEILING)], (
        "one page and no cursor, so the page asked for is the most the keeper will serve"
    )


def test_listing_ended_executions_asks_for_the_largest_page_the_keeper_serves() -> None:
    keeper = ListingKeeper(
        executions=[
            {"execution_id": NEWER_EXECUTION_ID},
            {"execution_id": OLDER_EXECUTION_ID},
        ],
    )
    turning = HttpTurning(http=keeper, base_url=BASE_URL, token=TOKEN)

    ended = turning.ended("19-bm")

    assert sorted(ended) == sorted([NEWER_EXECUTION_ID, OLDER_EXECUTION_ID])
    assert keeper.limits == [str(KEEPER_PAGE_CEILING)], (
        "one page and no cursor, so the page asked for is the most the keeper will serve"
    )
