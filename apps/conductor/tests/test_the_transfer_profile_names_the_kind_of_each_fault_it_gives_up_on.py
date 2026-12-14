"""What the transfer profile reads off a task, and what it raises when it cannot ask.

The profile is where the service's words become this package's. A fault
waiting will not cure becomes a failure with its kind, a fault a transfer
recovers from stays a transfer still going, and a question the service
could not answer becomes `NoAnswerError`, for the adapter to ask again.

`infra/transferring/transfers.py` imports a transfer library and a token
store this suite does not need, so it is loaded with both stood in for
and handed a client that answers with a task document written below.
Nothing here reaches the service.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from conductor.adapters.globus_move import FAILED, SUCCEEDED
from conductor.seams import (
    ACCESS_REFUSED,
    FAILURE_KINDS,
    INPUT_UNUSABLE,
    PLACE_UNAVAILABLE,
    NoAnswerError,
    Said,
)
from tests import _profiles


@pytest.fixture
def profile(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The transfer profile, loaded with the libraries it imports stood in for."""
    return _profiles.load(_profiles.TRANSFER, _profiles.TRANSFER_IMPORTS, monkeypatch)


@dataclass
class _Client:
    """The service's client, describing one task with this document or failing to."""

    task: dict[str, object] = field(default_factory=dict[str, object])
    failing: Exception | None = None

    cancelled: list[str] = field(default_factory=list[str])

    def get_task(self, reference: str) -> dict[str, object]:
        if self.failing is not None:
            raise self.failing
        return self.task

    def cancel_task(self, reference: str) -> dict[str, object]:
        if self.failing is not None:
            raise self.failing
        self.cancelled.append(reference)
        return {"code": "Canceled"}


def _said(profile: Any, task: dict[str, object]) -> Said:
    return profile.GlobusTransfers(client=_Client(task)).state("task-1")


@pytest.mark.parametrize(
    ("fault", "kind"),
    [
        ("FILE_NOT_FOUND", INPUT_UNUSABLE),
        ("PERMISSION_DENIED", ACCESS_REFUSED),
        ("ENDPOINT_NOT_FOUND", PLACE_UNAVAILABLE),
    ],
)
def test_a_fault_waiting_will_not_cure_reads_as_failed_with_its_kind(
    profile: Any, fault: str, kind: str
) -> None:
    said = _said(profile, {"status": "ACTIVE", "nice_status": fault, "faults": 3})

    assert said == Said(FAILED, f"{fault} after 3 attempts", kind)


def test_every_fault_the_profile_gives_up_on_names_a_kind_the_adapter_raises_as(
    profile: Any,
) -> None:
    unknown = {fault: kind for fault, kind in profile.HOPELESS.items() if kind not in FAILURE_KINDS}

    assert profile.HOPELESS
    assert not unknown, f"these faults name a kind no adapter raises as: {unknown}"


@pytest.mark.parametrize("fault", ["CONNECTION_FAILED", "ENDPOINT_TOO_BUSY", "OK", ""])
def test_a_fault_a_transfer_recovers_from_reads_as_still_going_with_no_kind(
    profile: Any, fault: str
) -> None:
    said = _said(profile, {"status": "ACTIVE", "nice_status": fault, "faults": 2})

    assert said == Said("ACTIVE", fault)
    assert not said.is_settled


@pytest.mark.parametrize(
    ("code", "kind"), [("FILE_NOT_FOUND", INPUT_UNUSABLE), ("CANCELED", "")], ids=["named", "not"]
)
def test_a_task_the_service_failed_reads_the_code_it_ended_on_and_that_codes_kind(
    profile: Any, code: str, kind: str
) -> None:
    task: dict[str, object] = {
        "status": "FAILED",
        "nice_status": None,
        "fatal_error": {"code": code, "description": "what the service wrote about it"},
    }

    assert _said(profile, task) == Said(FAILED, code, kind)


def test_a_task_the_service_failed_without_saying_why_fails_with_no_kind(profile: Any) -> None:
    said = _said(profile, {"status": "FAILED", "nice_status": None, "fatal_error": None})

    assert said == Said(FAILED)


def test_a_task_that_succeeded_reads_as_succeeded_with_no_kind(profile: Any) -> None:
    said = _said(profile, {"status": "SUCCEEDED", "nice_status": None})

    assert said == Said(SUCCEEDED)


def test_a_question_the_service_could_not_answer_raises_no_answer_without_the_sdks_text(
    profile: Any,
) -> None:
    failing = _profiles.GlobusError("GET https://transfer.example/task/task-1 answered 502")
    transfers = profile.GlobusTransfers(client=_Client(failing=failing))

    with pytest.raises(NoAnswerError) as unanswered:
        transfers.state("task-1")

    message = str(unanswered.value)
    assert "task-1" in message
    assert "GlobusError" in message
    assert "https://" not in message


def test_a_move_is_cancelled_by_asking_the_service_to_cancel_its_task(profile: Any) -> None:
    client = _Client()

    profile.GlobusTransfers(client=client).cancel("task-1")

    assert client.cancelled == ["task-1"]


def test_a_cancel_the_service_could_not_be_asked_raises_no_answer(profile: Any) -> None:
    transfers = profile.GlobusTransfers(client=_Client(failing=_profiles.GlobusError("down")))

    with pytest.raises(NoAnswerError):
        transfers.cancel("task-1")
