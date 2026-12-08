"""What kind of failure the compute profile reports, and when it reports it.

Three moments. Before submitting, the profile asks whether the place's
endpoint is up, because work sent to one that is down is held and gets no
result, which a walk would wait out and hand off as though it were
running. While a run goes, a question the service could not answer is
`NoAnswerError`, for the adapter to ask again. And once it settles, a run
the compute node refused before the command started says what kind of
refusal it was, in words the remote function writes out because the
package is not installed where it runs.

The profile is loaded with its libraries stood in for, the executor it
would build is replaced by one that keeps what reached it, and the remote
function is rebuilt from its source alone, so nothing here reaches the
service and a kind the node writes is read back through the profile
exactly as it would arrive.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from conductor.adapters.globus_process import FAILED
from conductor.seams import (
    ACCESS_REFUSED,
    PLACE_UNAVAILABLE,
    NoAnswerError,
    PlaceUnavailableError,
    Said,
)
from tests import _profiles

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


@pytest.fixture
def profile(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The compute profile, loaded with the libraries it imports stood in for."""
    return _profiles.load(_profiles.COMPUTE, _profiles.COMPUTE_IMPORTS, monkeypatch)


@pytest.fixture
def submitted(profile: Any, monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Every job that reached an executor, which takes the work and names it at once."""
    reached: list[object] = []

    class _Executor:
        def __init__(self, **_: object) -> None:
            pass

        def submit(self, function: object, job: object) -> SimpleNamespace:
            reached.append(job)
            return SimpleNamespace(task_id="task-1")

        def shutdown(self, **_: object) -> None:
            pass

    monkeypatch.setattr(profile, "Executor", _Executor)
    monkeypatch.setattr(profile, "ComputeSerializer", _nothing)
    monkeypatch.setattr(profile, "AllCodeStrategies", _nothing)
    return reached


def _nothing(*_: object, **__: object) -> None:
    """What builds a serializer here, since the executor it would be handed is a stand-in."""


@pytest.fixture
def remote() -> Callable[..., dict[str, Any]]:
    """`_reconstruct` rebuilt from its source alone, as the compute service rebuilds it."""
    return _profiles.rebuilt(_profiles.COMPUTE, "_reconstruct")


@dataclass
class _Client:
    """The compute service's client, answering from what it was handed or failing to."""

    endpoint: dict[str, object] = field(default_factory=lambda: {"status": "online"})
    result: dict[str, Any] = field(default_factory=dict[str, Any])
    failing: dict[str, Exception] = field(default_factory=dict[str, Exception])

    def _answer(self, call: str) -> None:
        if call in self.failing:
            raise self.failing[call]

    def get_endpoint_status(self, endpoint: str) -> dict[str, object]:
        self._answer("get_endpoint_status")
        return self.endpoint

    def get_task(self, reference: str) -> dict[str, object]:
        self._answer("get_task")
        return {"status": "success"}

    def get_result(self, reference: str) -> dict[str, Any]:
        self._answer("get_result")
        return self.result


def _computes(profile: Any, client: _Client, tmp_path: Path, image: str | None = None) -> Any:
    if image is None:
        made = tmp_path / "tomocupy.sif"
        made.write_text("", encoding="utf-8")
        image = str(made)
    return profile.GlobusComputes(
        client=client,
        endpoint="endpoint",
        user_endpoint_config={},
        image=image,
        setup_env="",
        bind_source=str(tmp_path / "bound"),
        bind_target="/data",
    )


def _submit(computes: Any, tmp_path: Path) -> str:
    place = tmp_path / "bound" / "cora"
    return computes.submit(
        source_path=f"{place}/runs/e1/scan_001.h5",
        settings={"rotation-axis": 1628.5},
        label=None,
        output_path=f"{place}/runs/e1_rec/",
    )


SDK_TEXT = "GET https://compute.example/v2/endpoints/an-endpoint-id/status answered 502"
"""What an SDK error says, which carries the service's address and the endpoint's id."""


@pytest.mark.parametrize("word", ["offline", "Offline"])
def test_a_place_the_service_reports_offline_is_refused_before_anything_is_submitted(
    word: str, profile: Any, submitted: list[object], tmp_path: Path
) -> None:
    computes = _computes(profile, _Client(endpoint={"status": word}), tmp_path)

    with pytest.raises(PlaceUnavailableError, match="offline"):
        _submit(computes, tmp_path)

    assert submitted == []


def test_a_place_the_service_cannot_say_anything_about_is_refused_without_the_sdks_text(
    profile: Any, submitted: list[object], tmp_path: Path
) -> None:
    client = _Client(failing={"get_endpoint_status": _profiles.GlobusError(SDK_TEXT)})

    with pytest.raises(PlaceUnavailableError) as refused:
        _submit(_computes(profile, client, tmp_path), tmp_path)

    assert submitted == []
    assert "GlobusError" in str(refused.value)
    assert "https://" not in str(refused.value)
    assert "an-endpoint-id" not in str(refused.value)


@pytest.mark.parametrize(
    "endpoint",
    [{"status": "online"}, {"status": "Online"}, {"status": "degraded"}, {}],
    ids=["online", "capitalised", "unknown-word", "no-status"],
)
def test_a_place_the_service_does_not_call_offline_is_submitted_to(
    endpoint: dict[str, object], profile: Any, submitted: list[object], tmp_path: Path
) -> None:
    reference = _submit(_computes(profile, _Client(endpoint=endpoint), tmp_path), tmp_path)

    assert reference == "task-1"
    assert len(submitted) == 1


@pytest.mark.parametrize("call", ["get_task", "get_result"])
def test_a_question_about_a_run_the_service_could_not_answer_raises_no_answer(
    call: str, profile: Any, tmp_path: Path
) -> None:
    client = _Client(result={"returncode": 0}, failing={call: _profiles.GlobusError(SDK_TEXT)})

    with pytest.raises(NoAnswerError) as unanswered:
        _computes(profile, client, tmp_path).state("task-1")

    assert "task-1" in str(unanswered.value)
    assert "https://" not in str(unanswered.value)


def test_a_run_the_node_refused_for_a_missing_image_reads_back_as_a_place_unavailable(
    profile: Any, remote: Callable[..., dict[str, Any]], tmp_path: Path
) -> None:
    missing = str(tmp_path / "nowhere" / "tomocupy.sif")
    computes = _computes(profile, _Client(), tmp_path, image=missing)
    place = tmp_path / "bound" / "cora"
    job = computes._job(f"{place}/scan_001.h5", {}, None, f"{place}/scan_001_rec/")

    said = _computes(profile, _Client(result=remote(job)), tmp_path).state("task-1")

    assert said.state == FAILED
    assert said.kind == PLACE_UNAVAILABLE
    assert "container image not found" in said.detail


def test_a_run_the_node_refused_for_an_output_folder_in_use_reads_back_with_no_kind(
    profile: Any, remote: Callable[..., dict[str, Any]], tmp_path: Path
) -> None:
    place = tmp_path / "bound" / "cora"
    used = place / "scan_001_rec"
    used.mkdir(parents=True)
    (used / "recon_00000.tiff").write_text("", encoding="utf-8")
    computes = _computes(profile, _Client(), tmp_path)
    job = computes._job(f"{place}/scan_001.h5", {}, None, f"{used}/")

    said = _computes(profile, _Client(result=remote(job)), tmp_path).state("task-1")

    assert said.state == FAILED
    assert said.kind == ""
    assert "already holds files" in said.detail


@pytest.mark.parametrize("kind", [ACCESS_REFUSED, "weather"], ids=["not-the-nodes", "unknown"])
def test_a_kind_the_node_cannot_name_reads_back_as_no_kind(
    kind: str, profile: Any, tmp_path: Path
) -> None:
    result = {"returncode": None, "error": "refused", "kind": kind}

    said = _computes(profile, _Client(result=result), tmp_path).state("task-1")

    assert said == Said(FAILED, "not run: refused")
