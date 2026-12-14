"""Recording finished collects, moves and processes in custody, over HTTP.

`HttpPlacing` against a keeper that is a double. It has to ask custody
page by page, read a conflict as already recorded rather than as a fault,
register what a process wrote in the place scheme against the step that
ran it, and record where a scan landed with no copy behind it. Finding
which steps finished is the log's business, in the tests of the poller
following it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest

from reporter.adapters.http_keeper import HttpPlacing, place_key_for
from reporter.placing import Move, Output
from reporter.seams import RefusedError
from tests._fakes import Answer, Sent

if TYPE_CHECKING:
    from collections.abc import Mapping

BASE = "http://keeper.test"


@dataclass
class _Keeper:
    """Answers each read by its path and each write with a status, recording both."""

    reads: dict[str, Any]
    statuses: list[int] = field(default_factory=lambda: [204])
    sent: list[Sent] = field(default_factory=list[Sent])
    created: UUID = field(default_factory=uuid4)

    def get(
        self,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Answer:
        self.sent.append(Sent("GET", url, params=params, headers=headers))
        path = url.removeprefix(BASE)
        answer = self.reads[path]
        if isinstance(answer, dict) and "pages" in answer:
            return Answer(200, answer["pages"][(params or {}).get("cursor", "")])
        return Answer(200, answer)

    def post(
        self,
        url: str,
        *,
        json: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Answer:
        self.sent.append(Sent("POST", url, json=json, headers=headers))
        status = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        body = {"dataset_id": str(self.created)} if status == 201 else None
        return Answer(status, body, text="refused" if status >= 400 else "")


def test_a_process_output_is_registered_in_the_place_scheme_against_the_step_that_ran_it() -> None:
    keeper = _Keeper(reads={}, statuses=[201])
    output = Output(execution_id=uuid4(), step_id=uuid4(), place="alcf", path="analysis/a_rec/")

    dataset_id = HttpPlacing(keeper, keeper, BASE, "token").produced(output, "alcf:analysis/a_rec/")

    sent = keeper.sent[0]
    assert dataset_id == keeper.created
    assert sent.url == f"{BASE}/datasets"
    assert sent.json == {
        "execution_id": str(output.execution_id),
        "step_id": str(output.step_id),
        "external_ref": {"scheme": "place", "value": "alcf:analysis/a_rec/"},
        "occurred_at": None,
    }
    assert sent.headers is not None
    assert str(output.step_id) in sent.headers["Idempotency-Key"]
    assert "alcf:analysis/a_rec/" in sent.headers["Idempotency-Key"]


def test_data_custody_did_not_hold_is_registered_against_the_move_at_its_origin() -> None:
    keeper = _Keeper(reads={}, statuses=[201])
    move = Move(
        execution_id=uuid4(), step_id=uuid4(), path="data/a.h5", origin="19-bm", destination="alcf"
    )

    dataset_id = HttpPlacing(keeper, keeper, BASE, "token").entered(move, "19-bm:data/a.h5")

    sent = keeper.sent[0]
    assert dataset_id == keeper.created
    assert sent.url == f"{BASE}/datasets"
    assert sent.json == {
        "execution_id": str(move.execution_id),
        "step_id": str(move.step_id),
        "external_ref": {"scheme": "place", "value": "19-bm:data/a.h5"},
        "occurred_at": None,
    }
    assert sent.headers is not None
    assert str(move.step_id) in sent.headers["Idempotency-Key"]
    assert "19-bm:data/a.h5" in sent.headers["Idempotency-Key"]


def test_a_refused_output_registration_is_raised_rather_than_counted() -> None:
    keeper = _Keeper(reads={}, statuses=[403])
    output = Output(execution_id=uuid4(), step_id=uuid4(), place="alcf", path="analysis/a_rec/")

    with pytest.raises(RefusedError):
        HttpPlacing(keeper, keeper, BASE, "token").produced(output, "alcf:analysis/a_rec/")


def _dataset(dataset_id: UUID, *refs: tuple[str, str]) -> dict[str, Any]:
    return {
        "dataset_id": str(dataset_id),
        "external_refs": [{"scheme": scheme, "value": value} for scheme, value in refs],
    }


def test_custody_is_asked_for_place_addresses_under_the_prefix_page_by_page() -> None:
    first, second = uuid4(), uuid4()
    keeper = _Keeper(
        reads={
            "/datasets": {
                "pages": {
                    "": {
                        "items": [
                            _dataset(
                                first,
                                ("place", "alcf:results/a.h5/"),
                                ("gpfs-file", "alcf:results/a.h5/"),
                            )
                        ],
                        "next_cursor": "page-2",
                    },
                    "page-2": {
                        "items": [_dataset(second, ("place", "alcf:results/b.h5/"))],
                        "next_cursor": None,
                    },
                }
            }
        }
    )

    found = HttpPlacing(keeper, keeper, BASE, "token").under("alcf:results/")

    assert found == [(first, "alcf:results/a.h5/"), (second, "alcf:results/b.h5/")]
    assert keeper.sent[0].params is not None
    assert keeper.sent[0].params["address_scheme"] == "place"
    assert keeper.sent[0].params["address_prefix"] == "alcf:results/"


def _a_finished_move() -> Move:
    return Move(
        execution_id=uuid4(),
        step_id=uuid4(),
        path="results/a.h5/",
        origin="alcf",
        destination="19-bm",
    )


def test_an_arrival_is_posted_with_the_move_as_the_work_that_made_the_copy() -> None:
    keeper, dataset_id, move = _Keeper(reads={}), uuid4(), _a_finished_move()

    news = HttpPlacing(keeper, keeper, BASE, "token").arrived(
        dataset_id, "19-bm:results/a.h5/", move
    )

    sent = keeper.sent[0]
    assert news is True
    assert sent.url == f"{BASE}/datasets/{dataset_id}/addresses"
    assert sent.json == {
        "external_ref": {"scheme": "place", "value": "19-bm:results/a.h5/"},
        "copied_by": {"execution_id": str(move.execution_id), "step_id": str(move.step_id)},
    }
    assert sent.headers is not None
    assert str(move.step_id) in sent.headers["Idempotency-Key"]


def test_an_address_the_dataset_already_holds_reads_as_already_recorded() -> None:
    keeper = _Keeper(reads={}, statuses=[409])

    news = HttpPlacing(keeper, keeper, BASE, "token").arrived(
        uuid4(), "19-bm:results/a.h5/", _a_finished_move()
    )

    assert news is False


def test_a_refusal_other_than_a_conflict_is_raised_rather_than_read_as_recorded() -> None:
    keeper = _Keeper(reads={}, statuses=[403])

    with pytest.raises(RefusedError):
        HttpPlacing(keeper, keeper, BASE, "token").arrived(
            uuid4(), "19-bm:results/a.h5/", _a_finished_move()
        )


def test_custody_is_asked_for_what_a_step_filed_page_by_page_with_every_address_held() -> None:
    step_id, first, second = uuid4(), uuid4(), uuid4()
    keeper = _Keeper(
        reads={
            "/datasets": {
                "pages": {
                    "": {
                        "items": [
                            _dataset(
                                first,
                                ("posix-file", "/data/cora/runs/p7/scan_047.h5"),
                                ("place", "19-bm:runs/p7/scan_047.h5"),
                            )
                        ],
                        "next_cursor": "page-2",
                    },
                    "page-2": {
                        "items": [_dataset(second, ("posix-file", "/data/cora/runs/p7/x.h5"))],
                        "next_cursor": None,
                    },
                }
            }
        }
    )

    found = HttpPlacing(keeper, keeper, BASE, "token").filed(step_id)

    assert found == [
        (
            first,
            (
                ("posix-file", "/data/cora/runs/p7/scan_047.h5"),
                ("place", "19-bm:runs/p7/scan_047.h5"),
            ),
        ),
        (second, (("posix-file", "/data/cora/runs/p7/x.h5"),)),
    ]
    assert [sent.params for sent in keeper.sent] == [
        {"step_id": str(step_id), "limit": "100"},
        {"step_id": str(step_id), "limit": "100", "cursor": "page-2"},
    ]


def test_a_scans_place_address_is_posted_with_no_copy_behind_it_under_the_place_key() -> None:
    keeper, dataset_id = _Keeper(reads={}), uuid4()

    news = HttpPlacing(keeper, keeper, BASE, "token").placed(
        dataset_id, "19-bm:runs/p7/scan_047.h5"
    )

    sent = keeper.sent[0]
    assert news is True
    assert sent.url == f"{BASE}/datasets/{dataset_id}/addresses"
    assert sent.json == {"external_ref": {"scheme": "place", "value": "19-bm:runs/p7/scan_047.h5"}}
    assert sent.headers is not None
    assert sent.headers["Idempotency-Key"] == place_key_for(dataset_id, "19-bm:runs/p7/scan_047.h5")


def test_a_place_address_the_scan_already_holds_reads_as_already_recorded() -> None:
    keeper = _Keeper(reads={}, statuses=[409])

    news = HttpPlacing(keeper, keeper, BASE, "token").placed(uuid4(), "19-bm:runs/p7/a.h5")

    assert news is False


def test_a_refused_place_address_is_raised_rather_than_read_as_recorded() -> None:
    keeper = _Keeper(reads={}, statuses=[403])

    with pytest.raises(RefusedError):
        HttpPlacing(keeper, keeper, BASE, "token").placed(uuid4(), "19-bm:runs/p7/a.h5")
