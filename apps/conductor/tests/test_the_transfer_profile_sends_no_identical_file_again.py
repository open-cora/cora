"""What the transfer profile asks Transfer to do with a file the destination already holds.

`Transferring` promises that a file already there with the same contents
is not sent again and one that differs is replaced. Transfer keeps that
promise only when a task is submitted with a sync level, and rewrites
every file when it is submitted with none. It checksums a file it sent
only when asked, too, and a task submitted without asking was measured
unverified. So these read the task the profile builds rather than
trusting either setting by name.

The profile is loaded with its libraries stood in for, and the task
document it builds is captured by a stand-in for the SDK's that records
what it was given.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from conductor.adapters.globus_move import Item
from tests import _profiles


class _TransferData(dict[str, Any]):
    """The SDK's task document, recording the options and items it was given."""

    def __init__(self, **options: Any) -> None:
        super().__init__(options)
        self.added: list[tuple[str, str, bool]] = []

    def add_item(self, source: str, destination: str, *, recursive: bool = False) -> None:
        self.added.append((source, destination, recursive))


@dataclass
class _Client:
    """The service's client, keeping every task it was handed."""

    submitted: list[_TransferData] = field(default_factory=list[_TransferData])

    def submit_transfer(self, data: _TransferData) -> dict[str, str]:
        self.submitted.append(data)
        return {"task_id": "task-1"}


@pytest.fixture
def submitted(monkeypatch: pytest.MonkeyPatch) -> _TransferData:
    """The one task the profile hands the service for a move of one file."""
    profile = _profiles.load(_profiles.TRANSFER, _profiles.TRANSFER_IMPORTS, monkeypatch)
    monkeypatch.setattr(profile, "TransferData", _TransferData)
    client = _Client()

    reference = profile.GlobusTransfers(client=client).submit(
        source="beamline",
        destination="eagle",
        items=(Item("/raw/scan.h5", "/imaging/raw/scan.h5"),),
        label="cora e s",
    )

    assert reference == "task-1"
    assert len(client.submitted) == 1
    return client.submitted[0]


def test_a_move_is_submitted_to_skip_a_file_the_destination_holds_with_the_same_checksum(
    submitted: _TransferData,
) -> None:
    assert submitted["sync_level"] == "checksum"


def test_a_move_is_submitted_to_verify_each_file_it_sends_by_checksum_once_it_lands(
    submitted: _TransferData,
) -> None:
    assert submitted["verify_checksum"] is True


def test_a_move_submitted_with_a_sync_level_still_carries_its_endpoints_label_and_item(
    submitted: _TransferData,
) -> None:
    assert submitted["source_endpoint"] == "beamline"
    assert submitted["destination_endpoint"] == "eagle"
    assert submitted["label"] == "cora e s"
    assert submitted.added == [("/raw/scan.h5", "/imaging/raw/scan.h5", False)]
