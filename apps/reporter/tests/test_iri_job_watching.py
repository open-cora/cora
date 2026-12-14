"""What the IRI job watcher makes of what a facility says about a batch job.

The adapter takes a callable rather than a client, so everything here
runs without a network or a credential. The case worth reading is the
job the facility calls completed whose program exited non-zero.
"""

from __future__ import annotations

from typing import Any

import pytest

from reporter.adapters.globus_transfer_tasks import GlobusTransferTasks
from reporter.adapters.iri_jobs import IriJobs
from reporter.watching import Ending, UnknownWorkError, across

REFERENCE = "iri|a-resource|1234.pbs"


def _jobs(status: dict[str, Any], asked: list[tuple[str, str]] | None = None) -> IriJobs:
    def get_job(resource: str, job: str) -> Any:
        if asked is not None:
            asked.append((resource, job))
        return {"id": job, "status": status}

    return IriJobs(get_job=get_job)


def test_a_job_is_asked_after_by_the_resource_and_id_its_reference_names() -> None:
    asked: list[tuple[str, str]] = []
    _jobs({"state": "queued"}, asked).ending(REFERENCE)

    assert asked == [("a-resource", "1234.pbs")]


@pytest.mark.parametrize("status", [{"state": "completed", "exit_code": 0}, {"state": "completed"}])
def test_a_completed_job_whose_program_succeeded_is_reported_as_completed(
    status: dict[str, Any],
) -> None:
    assert _jobs(status).ending(REFERENCE) == Ending("Completed")


def test_a_completed_job_whose_program_exited_non_zero_is_failed_rather_than_claimed() -> None:
    said = _jobs({"state": "completed", "exit_code": 3}).ending(REFERENCE)

    assert said == Ending("Failed", "completed, exit 3")


def test_a_job_that_failed_is_failed_with_what_the_facility_said() -> None:
    said = _jobs({"state": "failed", "exit_code": 271, "message": "walltime"}).ending(REFERENCE)

    assert said == Ending("Failed", "failed, exit 271: walltime")


@pytest.mark.parametrize(
    ("status", "detail"),
    [
        ({"state": "canceled"}, "canceled"),
        (
            {"state": "canceled", "exit_code": 271, "message": "by request"},
            "canceled, exit 271: by request",
        ),
        ({"state": "canceled", "exit_code": -29}, "canceled, exit -29"),
    ],
)
def test_a_job_that_was_canceled_is_aborted_with_what_the_facility_said(
    status: dict[str, Any], detail: str
) -> None:
    assert _jobs(status).ending(REFERENCE) == Ending("Aborted", detail)


@pytest.mark.parametrize("code", [75, -29])
def test_a_job_left_unfinished_or_out_of_walltime_is_failed_saying_it_can_carry_on(
    code: int,
) -> None:
    said = _jobs({"state": "completed", "exit_code": code}).ending(REFERENCE)

    assert said is not None
    assert said.report == "Failed"
    assert said.detail.startswith("unfinished")


@pytest.mark.parametrize("state", ["new", "queued", "held", "active", "a-word-nobody-has-seen"])
def test_a_job_in_any_other_state_is_left_running(state: str) -> None:
    assert _jobs({"state": state}).ending(REFERENCE) is None


@pytest.mark.parametrize(
    "reference",
    [
        "6f1c2a8e-3b4d-4c5e-8f90-1a2b3c4d5e6f",
        "tomoscan|19bm:TomoScan:|a|b",
        "iri|a-resource",
        "iri||",
    ],
)
def test_a_reference_that_names_no_iri_job_is_not_recognised(reference: str) -> None:
    asked: list[tuple[str, str]] = []

    with pytest.raises(UnknownWorkError):
        _jobs({"state": "completed"}, asked).ending(reference)
    assert asked == []


def test_a_question_without_an_answer_raises_rather_than_reporting() -> None:
    def unanswered(resource: str, job: str) -> Any:
        raise ConnectionError("reset")

    with pytest.raises(ConnectionError):
        IriJobs(get_job=unanswered).ending(REFERENCE)


def test_a_job_reference_reaches_the_iri_watcher_past_a_transfer_watcher_asked_first() -> None:
    """The transfer watcher re-raises anything but a not-found, so it must not ask at all."""

    def refuses(_: str) -> Any:
        raise RuntimeError("a malformed id")

    watching = across((GlobusTransferTasks(get_task=refuses), _jobs({"state": "completed"})))

    assert watching.ending(REFERENCE) == Ending("Completed")


class _Answered:
    def raise_for_status(self) -> None:
        return None

    def json(self) -> Any:
        return {"id": "1234.pbs", "status": {"state": "active"}}


def test_the_iri_far_side_asks_the_api_the_unit_names_with_a_fresh_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import alcf_tokens.auth

    import reporter.__main__ as entrypoint

    sent: list[tuple[str, dict[str, Any]]] = []

    class _Client:
        def __init__(self, **_: Any) -> None:
            pass

        def get(self, url: str, **given: Any) -> _Answered:
            sent.append((url, given))
            return _Answered()

    tokens = iter(["first", "second"])

    def handed_out(_: object) -> str:
        return next(tokens)

    monkeypatch.setattr(entrypoint.httpx, "Client", _Client)
    monkeypatch.setattr(alcf_tokens.auth, "get_access_token", handed_out)
    monkeypatch.setenv(entrypoint.IRI_API_VARIABLE, "https://iri.example.org/api/v2/")

    watching = entrypoint.far_side("iri")
    watching.ending(REFERENCE)
    watching.ending(REFERENCE)

    assert [url for url, _ in sent] == [
        "https://iri.example.org/api/v2/compute/status/a-resource/1234.pbs"
    ] * 2
    assert [given["headers"]["Authorization"] for _, given in sent] == [
        "Bearer first",
        "Bearer second",
    ]
    assert sent[0][1]["params"] == {"historical": "true"}


def test_the_iri_far_side_without_an_api_to_ask_is_refused_at_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import reporter.__main__ as entrypoint
    from reporter.config import ConfigError

    monkeypatch.delenv(entrypoint.IRI_API_VARIABLE, raising=False)

    with pytest.raises(ConfigError, match=entrypoint.IRI_API_VARIABLE):
        entrypoint.far_side("iri")
